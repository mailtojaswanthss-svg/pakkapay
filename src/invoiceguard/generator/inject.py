"""Inject labelled errors into the clean corpus.

Hard errors break a GST or matching rule, so exact checks can catch them.
Soft patterns pass every rule; only comparing against history can spot them.
Each injector edits the corpus in place, records a label, and returns False
when it can't apply to the chosen invoice (the caller then tries another).
"""

import math
import random
import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from invoiceguard.config import RateTable
from invoiceguard.domain import BankTxn, Invoice, money
from invoiceguard.generator.bank import counterparty
from invoiceguard.generator.corpus import Corpus
from invoiceguard.generator.invoices import finalize_totals, po_from_invoice_lines, recompute
from invoiceguard.rules.gstin import CHARSET, check_character

HARD_CODES = (
    "GSTIN_INVALID",
    "TAX_SPLIT_WRONG",
    "TAX_RATE_MISMATCH",
    "TOTAL_MISMATCH",
    "FIELD_MISSING",
    "DUPLICATE",
    "PO_MISMATCH",
    "PRICE_ANOMALY",
    "PLACE_OF_SUPPLY_SUSPECT",
    "DATE_SUSPECT",
    "PAYMENT_MISMATCH",
)
SOFT_CODES = ("SPLIT_INVOICE", "NEAR_DUPLICATE", "QTY_UNUSUAL", "ROUND_TOTAL")
SERIES_CODES = ("PRICE_CREEP", "NEW_SUPPLIER_LARGE")
# Errors that can share an invoice, applied in this order so later edits don't undo earlier ones.
COMBINABLE_ORDER = (
    "PO_MISMATCH",
    "TAX_RATE_MISMATCH",
    "TAX_SPLIT_WRONG",
    "GSTIN_INVALID",
    "FIELD_MISSING",
    "TOTAL_MISMATCH",
    "PAYMENT_MISMATCH",
)

GST2_START = date(2025, 9, 22)  # rate rationalisation (CBIC Notification 9/2025-CT(Rate))
SLABS_BEFORE = (Decimal(5), Decimal(12), Decimal(18), Decimal(28))
SLABS_AFTER = (Decimal(5), Decimal(18), Decimal(40))
INVALID_STATE_CODES = ("00", "40", "45", "50")
MAX_ATTEMPTS = 6


@dataclass(frozen=True)
class PendingBankError:
    invoice_id: str
    code: str
    variant: str


def _bump_number(number: str, by: int) -> str:
    match = re.search(r"(\d+)$", number)
    if not match:
        return f"{number}-{by}"
    digits = match.group(1)
    return number[: match.start()] + str(int(digits) + by).zfill(len(digits))


class Injector:
    def __init__(
        self,
        rng: random.Random,
        corpus: Corpus,
        rates: RateTable,
        approval_limit: int,
        states: list[str],
    ) -> None:
        self.rng = rng
        self.c = corpus
        self.rates = rates
        self.approval_limit = Decimal(approval_limit)
        self.states = states
        self.pending: list[PendingBankError] = []

    # ---------- helpers ----------

    def _copy(self, inv: Invoice, days_later: int) -> Invoice:
        new = inv.model_copy(deep=True)
        new.id = self.c.new_invoice_id()
        # Copies never land after the dataset's end: a later date would be a real
        # (unlabelled) DATE_SUSPECT error.
        new.date = min(inv.date + timedelta(days=days_later), self.c.end_date)
        self._rerate(new)
        self.c.add_invoice(new, self.c.po_of_invoice[inv.id])
        return new

    def _rerate(self, inv: Invoice) -> None:
        """Apply the correct rate for the (possibly changed) invoice date."""
        for line in inv.lines:
            if line.hsn_sac:
                rate = self.rates.rate_for(line.hsn_sac, inv.date)
                if rate is not None:
                    line.tax_rate = rate
        recompute(inv)

    def _unused_number(self, inv: Invoice, start_by: int) -> str:
        used = {i.number for i in self.c.invoices.values() if i.supplier_id == inv.supplier_id}
        by = start_by
        while (candidate := _bump_number(inv.number, by)) in used:
            by += 1
        return candidate

    def _set_line_price(self, inv: Invoice, index: int, price: Decimal) -> None:
        line = inv.lines[index]
        line.unit_price = money(price)
        line.amount = money(line.quantity * line.unit_price)

    def _set_line_qty(self, inv: Invoice, index: int, qty: Decimal) -> None:
        line = inv.lines[index]
        line.quantity = qty
        line.amount = money(line.quantity * line.unit_price)

    def _sync_po(self, inv: Invoice) -> None:
        po_from_invoice_lines(self.c.po_for(inv.id), inv.lines)

    # ---------- hard errors ----------

    def gstin_invalid(self, inv: Invoice, combined: bool) -> bool:
        gstin = inv.supplier.gstin or ""
        variant = self.rng.choice(("check_char", "length", "state_code"))
        if variant == "check_char":
            wrong = self.rng.choice([ch for ch in CHARSET if ch != gstin[14]])
            inv.supplier.gstin = gstin[:14] + wrong
        elif variant == "length":
            pos = self.rng.randint(2, 13)
            inv.supplier.gstin = gstin[:pos] + gstin[pos + 1 :]
        else:
            first_14 = self.rng.choice(INVALID_STATE_CODES) + gstin[2:14]
            inv.supplier.gstin = first_14 + check_character(first_14)
        self.c.label(inv.id, "GSTIN_INVALID", "hard", variant)
        return True

    def tax_split_wrong(self, inv: Invoice, combined: bool) -> bool:
        if inv.igst == 0:
            inv.igst, inv.cgst, inv.sgst = inv.cgst + inv.sgst, money(0), money(0)
            variant = "igst_on_intra_state"
        else:
            half = money(inv.igst / 2)
            inv.cgst, inv.sgst, inv.igst = half, half, money(0)
            variant = "cgst_sgst_on_inter_state"
        finalize_totals(inv)
        self.c.label(inv.id, "TAX_SPLIT_WRONG", "hard", variant)
        return True

    def tax_rate_mismatch(self, inv: Invoice, combined: bool) -> bool:
        candidates = [i for i, line in enumerate(inv.lines) if line.hsn_sac]
        if not candidates:
            return False
        line = inv.lines[self.rng.choice(candidates)]
        correct = line.tax_rate
        stale = None
        if inv.date >= GST2_START and line.hsn_sac:
            stale = self.rates.rate_for(line.hsn_sac, GST2_START - timedelta(days=1))
        if stale is not None and stale != correct and self.rng.random() < 0.6:
            new, kind = stale, "stale_rate"  # supplier still charging the pre-2025 rate
        else:
            slabs = SLABS_AFTER if inv.date >= GST2_START else SLABS_BEFORE
            new, kind = self.rng.choice([s for s in slabs if s != correct]), "wrong_slab"
        line.tax_rate = new
        recompute(inv)
        self.c.label(inv.id, "TAX_RATE_MISMATCH", "hard", f"{kind}:{correct}->{new}")
        return True

    def total_mismatch(self, inv: Invoice, combined: bool) -> bool:
        variant = "grand_total" if combined else self.rng.choice(("line_amount", "grand_total"))
        sign = self.rng.choice((1, -1))
        if variant == "line_amount":
            line = self.rng.choice(inv.lines)
            delta = max(Decimal(10), money(line.amount * Decimal(str(self.rng.uniform(0.02, 0.2)))))
            line.amount = money(line.amount + sign * delta)
            recompute(inv)  # downstream sums stay consistent; qty × price no longer does
        else:
            inv.total = inv.total + sign * Decimal(self.rng.randint(10, 2000))
        self.c.label(inv.id, "TOTAL_MISMATCH", "hard", variant)
        return True

    def field_missing(self, inv: Invoice, combined: bool) -> bool:
        options = ["hsn_sac", "buyer_gstin"] + ([] if combined else ["place_of_supply"])
        variant = self.rng.choice(options)
        if variant == "hsn_sac":
            # Not a line whose rate was already made wrong: without its HSN that
            # earlier error could no longer be detected by anyone.
            correct = [
                line
                for line in inv.lines
                if line.hsn_sac and self.rates.rate_for(line.hsn_sac, inv.date) == line.tax_rate
            ]
            if not correct:
                return False
            self.rng.choice(correct).hsn_sac = None
        elif variant == "buyer_gstin":
            inv.buyer.gstin = None
        else:
            inv.place_of_supply = None
        self.c.label(inv.id, "FIELD_MISSING", "hard", variant)
        return True

    def duplicate(self, inv: Invoice, combined: bool) -> bool:
        if self.rng.random() < 0.5:
            new = self._copy(inv, self.rng.randint(0, 3))
            variant = "resend_same_number"
        else:
            new = self._copy(inv, self.rng.randint(1, 6))
            new.number = self._unused_number(inv, self.rng.randint(20, 60))
            variant = "same_items_new_number"
        self.c.label(new.id, "DUPLICATE", "hard", variant)
        return True

    def po_mismatch(self, inv: Invoice, combined: bool) -> bool:
        variant = self.rng.choice(("quantity", "price", "unknown_po"))
        i = self.rng.randrange(len(inv.lines))
        if variant == "quantity":
            qty = inv.lines[i].quantity
            self._set_line_qty(
                inv, i, qty + max(1, round(qty * Decimal(str(self.rng.uniform(0.1, 0.3)))))
            )
        elif variant == "price":
            self._set_line_price(
                inv, i, inv.lines[i].unit_price * Decimal(str(self.rng.uniform(1.05, 1.15)))
            )
        else:
            inv.po_number = f"PO/{inv.date.year % 100:02d}/{self.rng.randint(90000, 99999)}"
        recompute(inv)
        self.c.label(inv.id, "PO_MISMATCH", "hard", variant)
        return True

    def price_anomaly(self, inv: Invoice, combined: bool) -> bool:
        i = self.rng.randrange(len(inv.lines))
        factor = self.rng.uniform(2.5, 4.0)
        self._set_line_price(inv, i, inv.lines[i].unit_price * Decimal(str(factor)))
        recompute(inv)
        self._sync_po(inv)  # the PO was raised at the inflated price too
        self.c.label(inv.id, "PRICE_ANOMALY", "hard", f"x{factor:.1f}")
        return True

    def place_of_supply_suspect(self, inv: Invoice, combined: bool) -> bool:
        new = self.rng.choice([s for s in self.states if s != inv.buyer.state_code])
        old = inv.place_of_supply
        inv.place_of_supply = new
        recompute(inv)  # taxes follow the stated place of supply, so only the place is wrong
        self.c.label(inv.id, "PLACE_OF_SUPPLY_SUSPECT", "hard", f"{old}->{new}")
        return True

    def date_suspect(self, inv: Invoice, combined: bool) -> bool:
        variant = self.rng.choice(("future_date", "outside_po_validity", "after_payment"))
        if variant == "future_date":
            inv.date = self.c.end_date + timedelta(days=self.rng.randint(30, 120))
        elif variant == "outside_po_validity":
            inv.date = self.c.po_for(inv.id).valid_until + timedelta(days=self.rng.randint(5, 40))
        else:
            self.pending.append(PendingBankError(inv.id, "DATE_SUSPECT", variant))
            return True  # labelled when the bank error is applied
        self._rerate(inv)
        self.c.label(inv.id, "DATE_SUSPECT", "hard", variant)
        return True

    def payment_mismatch(self, inv: Invoice, combined: bool) -> bool:
        variant = self.rng.choice(("amount", "reference"))
        self.pending.append(PendingBankError(inv.id, "PAYMENT_MISMATCH", variant))
        return True

    # ---------- soft patterns ----------

    def split_invoice(self, inv: Invoice, combined: bool) -> bool:
        line = inv.lines[0]
        unit_gross = line.unit_price * (1 + line.tax_rate / 100)
        if unit_gross > self.approval_limit * Decimal("0.6"):
            return False
        qtys = [
            Decimal(
                max(
                    1,
                    math.floor(
                        self.approval_limit * Decimal(str(self.rng.uniform(0.7, 0.95))) / unit_gross
                    ),
                )
            )
            for _ in range(2)
        ]
        inv.lines = [line]
        self._set_line_qty(inv, 0, qtys[0])
        recompute(inv)
        second = self._copy(inv, self.rng.randint(0, 2))
        second.number = self._unused_number(inv, 1)
        self._set_line_qty(second, 0, qtys[1])
        recompute(second)
        both = line.model_copy()
        both.quantity = qtys[0] + qtys[1]
        po_from_invoice_lines(self.c.po_for(inv.id), [both])
        for target in (inv, second):
            self.c.label(target.id, "SPLIT_INVOICE", "soft", f"limit={self.approval_limit}")
        return True

    def near_duplicate(self, inv: Invoice, combined: bool) -> bool:
        new = self._copy(inv, self.rng.randint(2, 10))
        new.number = self._unused_number(inv, self.rng.randint(5, 40))
        i = self.rng.randrange(len(new.lines))
        if self.rng.random() < 0.5:
            qty = new.lines[i].quantity
            self._set_line_qty(
                new, i, max(Decimal(1), qty + self.rng.choice((-3, -2, -1, 1, 2, 3)))
            )
            variant = "quantity_changed"
        else:
            factor = 1 + self.rng.choice((1, -1)) * self.rng.uniform(0.01, 0.04)
            self._set_line_price(new, i, new.lines[i].unit_price * Decimal(str(factor)))
            variant = "price_changed"
        recompute(new)
        self.c.label(new.id, "NEAR_DUPLICATE", "soft", variant)
        return True

    def qty_unusual(self, inv: Invoice, combined: bool) -> bool:
        i = self.rng.randrange(len(inv.lines))
        factor = self.rng.randint(5, 10)
        self._set_line_qty(inv, i, inv.lines[i].quantity * factor)
        recompute(inv)
        self._sync_po(inv)
        self.c.label(inv.id, "QTY_UNUSUAL", "soft", f"x{factor}")
        return True

    def round_total(self, inv: Invoice, combined: bool) -> bool:
        target = Decimal(self.rng.choice((25000, 50000, 75000, 100000, 150000, 200000)))
        trial = inv.model_copy(deep=True)  # only apply if the round total works out
        line = trial.lines[0]
        line.quantity = Decimal(1)
        line.unit_price = money(target / (1 + line.tax_rate / 100))
        line.amount = line.unit_price
        trial.lines = [line]
        recompute(trial)
        if trial.total != target:
            return False
        inv.lines = trial.lines
        recompute(inv)
        self._sync_po(inv)
        self.c.label(inv.id, "ROUND_TOTAL", "soft", f"total={target}")
        return True

    # ---------- series patterns (applied before random targets) ----------

    def price_creep(self, n_series: int, monthly: float = 0.025, label_from: float = 1.10) -> None:
        by_pair: dict[tuple[str, str], list[Invoice]] = {}
        for inv in self.c.invoices.values():
            for line in inv.lines:
                if line.hsn_sac:
                    by_pair.setdefault((inv.supplier_id, line.hsn_sac), []).append(inv)
        pairs = sorted(p for p, invs in by_pair.items() if len(invs) >= 8)
        for supplier_id, hsn in self.rng.sample(pairs, k=min(n_series, len(pairs))):
            series = sorted(by_pair[(supplier_id, hsn)], key=lambda i: i.date)
            start = series[2].date
            for inv in series[3:]:
                factor = min(1.6, 1 + monthly * (inv.date - start).days / 30)
                for i, line in enumerate(inv.lines):
                    if line.hsn_sac == hsn:
                        self._set_line_price(inv, i, line.unit_price * Decimal(str(factor)))
                recompute(inv)
                self._sync_po(inv)
                if factor >= label_from:
                    self.c.label(inv.id, "PRICE_CREEP", "soft", f"x{factor:.2f}")

    def new_supplier_large(self, late_supplier_ids: list[str], n: int) -> None:
        for supplier_id in self.rng.sample(late_supplier_ids, k=min(n, len(late_supplier_ids))):
            invs = sorted(
                (i for i in self.c.invoices.values() if i.supplier_id == supplier_id),
                key=lambda i: i.date,
            )
            if not invs:
                continue
            first = invs[0]
            factor = self.rng.randint(5, 8)
            for i, line in enumerate(first.lines):
                self._set_line_qty(first, i, line.quantity * factor)
            recompute(first)
            self._sync_po(first)
            self.c.label(first.id, "NEW_SUPPLIER_LARGE", "soft", f"x{factor}")

    # ---------- driver ----------

    def run(self, error_rate: float, two_error_share: float, soft_share: float) -> None:
        clean_ids = [i for i in self.c.invoices if i not in self.c.labels]
        targets = self.rng.sample(clean_ids, k=round(error_rate * len(clean_ids)))
        for invoice_id in targets:
            inv = self.c.invoices[invoice_id]
            pool = SOFT_CODES if self.rng.random() < soft_share else HARD_CODES
            codes = [self.rng.choice(pool)]
            if codes[0] in COMBINABLE_ORDER and self.rng.random() < two_error_share:
                codes.append(self.rng.choice([c for c in COMBINABLE_ORDER if c != codes[0]]))
                codes.sort(key=COMBINABLE_ORDER.index)
            combined = len(codes) > 1
            for code in codes:
                for _ in range(MAX_ATTEMPTS):
                    if getattr(self, code.lower())(inv, combined):
                        break
                    code = self.rng.choice([c for c in pool if c not in codes])

    def apply_bank_errors(self) -> None:
        for pending in self.pending:
            inv = self.c.invoices[pending.invoice_id]
            txns = self._ensure_paid(inv)
            if pending.code == "DATE_SUSPECT":
                for txn in txns:
                    txn.date = inv.date - timedelta(days=self.rng.randint(3, 20))
            elif pending.variant == "amount":
                delta = max(
                    Decimal(50), money(inv.total * Decimal(str(self.rng.uniform(0.02, 0.1))))
                )
                txns[-1].amount = money(txns[-1].amount + self.rng.choice((1, -1)) * delta)
            else:
                others = [
                    i.number
                    for i in self.c.invoices.values()
                    if i.supplier_id == inv.supplier_id and i.number != inv.number
                ]
                if not others:
                    txns[-1].amount = money(txns[-1].amount + 100)
                    self.c.label(inv.id, pending.code, "hard", "amount")
                    continue
                wrong_number = self.rng.choice(others)
                for txn in txns:
                    txn.reference = f"NEFT/{self.rng.randint(10**11, 10**12 - 1)}/{wrong_number}"
            self.c.label(inv.id, pending.code, "hard", pending.variant)

    def _ensure_paid(self, inv: Invoice) -> list[BankTxn]:
        if inv.id not in self.c.payments:
            txn = BankTxn(
                id=f"TX{len(self.c.txns) + 1:06d}",
                date=inv.date + timedelta(days=self.rng.randint(7, 45)),
                amount=inv.total,
                reference=f"NEFT/{self.rng.randint(10**11, 10**12 - 1)}/{inv.number}",
                counterparty=counterparty(inv),
            )
            self.c.txns[txn.id] = txn
            self.c.payments[inv.id] = [txn.id]
        return [self.c.txns[t] for t in self.c.payments[inv.id]]
