"""Bank reconciliation: decide which bank payments paid which invoice.

This runs over all invoices at once, because a payment can only pay one
invoice: the confident matches are made first, and what is left over is used
for the harder cases. The passes, in order:

1. Reference: payments that name the invoice number and add up to its total.
2. Amount: unlabelled payments from the same supplier that add up to the total
   (bank references often don't mention the invoice; payments can be split).
3. Wrong reference: a payment for exactly this total that names another invoice.
4. Wrong amount: payments that name this invoice but don't add up, or an
   unlabelled payment that is close to the total but not equal.
"""

import datetime as dt
import re
from dataclasses import dataclass, field
from decimal import Decimal
from itertools import combinations

from invoiceguard.domain import BankTxn
from invoiceguard.matching.data import bank_name
from invoiceguard.rules.types import Finding
from invoiceguard.settings import MatchingSettings

MAX_PARTS = 3  # an invoice is paid in at most this many bank payments


@dataclass(frozen=True)
class PayInvoice:
    """The few invoice fields bank reconciliation needs."""

    id: str
    number: str
    supplier_name: str
    date: dt.date
    total: Decimal


@dataclass
class PaymentMatch:
    txns: list[BankTxn] = field(default_factory=list)
    how: str = "unpaid"  # reference | amount | wrong_reference | wrong_amount | unpaid
    findings: list[Finding] = field(default_factory=list)

    @property
    def paid(self) -> Decimal:
        return sum((t.amount for t in self.txns), Decimal(0))


def mentions(reference: str, number: str) -> bool:
    """True if the bank reference contains the invoice number as a whole token.

    "NEFT/123/AB-0012" mentions "AB-0012" but not "AB-001".
    """
    if number.upper() not in reference.upper():  # cheap check first; the regex is slow
        return False
    pattern = rf"(?<![A-Za-z0-9]){re.escape(number)}(?![A-Za-z0-9])"
    return re.search(pattern, reference, flags=re.IGNORECASE) is not None


def _subset_summing_to(
    txns: list[BankTxn], target: Decimal, tolerance: Decimal
) -> list[BankTxn] | None:
    """The smallest group of payments that adds up to the target, if there is one."""
    for size in range(1, min(MAX_PARTS, len(txns)) + 1):
        for group in combinations(txns, size):
            if abs(sum((t.amount for t in group), Decimal(0)) - target) <= tolerance:
                return list(group)
    return None


def _finding(inv: PayInvoice, match: PaymentMatch, message: str) -> Finding:
    return Finding(
        code="PAYMENT_MISMATCH",
        severity="warn",
        message=message,
        evidence={
            "invoice_total": str(inv.total),
            "paid": str(match.paid),
            "payments": ", ".join(f"{t.id} {t.amount} '{t.reference}'" for t in match.txns),
        },
        source="matcher",
    )


def reconcile_payments(
    invoices: list[PayInvoice], txns: list[BankTxn], settings: MatchingSettings
) -> dict[str, PaymentMatch]:
    tolerance = Decimal(str(settings.payment_amount_tolerance))
    by_party: dict[str, list[BankTxn]] = {}
    for txn in txns:
        by_party.setdefault(txn.counterparty, []).append(txn)
    numbers_by_party: dict[str, set[str]] = {}
    for inv in invoices:
        numbers_by_party.setdefault(bank_name(inv.supplier_name), set()).add(inv.number)

    # Which invoice numbers does each payment name? (none = an unlabelled payment)
    names: dict[str, set[str]] = {
        t.id: {n for n in numbers_by_party.get(t.counterparty, ()) if mentions(t.reference, n)}
        for t in txns
    }
    used: set[str] = set()
    result = {inv.id: PaymentMatch() for inv in invoices}

    def candidates(inv: PayInvoice) -> list[BankTxn]:
        """Unused payments to this supplier, near the invoice date, closest date first."""
        earliest = inv.date - dt.timedelta(days=settings.payment_days_before)
        latest = inv.date + dt.timedelta(days=settings.payment_days_after)
        pool = [
            t
            for t in by_party.get(bank_name(inv.supplier_name), [])
            if t.id not in used and earliest <= t.date <= latest
        ]
        return sorted(pool, key=lambda t: abs((t.date - inv.date).days))

    def allocate(inv: PayInvoice, group: list[BankTxn], how: str) -> PaymentMatch:
        used.update(t.id for t in group)
        result[inv.id] = PaymentMatch(group, how)
        return result[inv.id]

    def unmatched() -> list[PayInvoice]:
        return [inv for inv in invoices if result[inv.id].how == "unpaid"]

    # Pass 1: payments that name this invoice and add up to its total.
    for inv in unmatched():
        named = [t for t in candidates(inv) if inv.number in names[t.id]]
        group = _subset_summing_to(named, inv.total, tolerance)
        if group:
            allocate(inv, group, "reference")

    # Pass 2: add unlabelled payments (covers split payments and vague references).
    for inv in unmatched():
        pool = [t for t in candidates(inv) if inv.number in names[t.id] or not names[t.id]]
        group = _subset_summing_to(pool, inv.total, tolerance)
        if group:
            allocate(inv, group, "amount")

    # Pass 3: the exact amount was paid, but the reference names another invoice.
    for inv in unmatched():
        group = _subset_summing_to(candidates(inv), inv.total, tolerance)
        if group:
            match = allocate(inv, group, "wrong_reference")
            message = f"Paid in full, but the bank reference doesn't name invoice {inv.number}"
            match.findings.append(_finding(inv, match, message))

    # Pass 4: something was paid against this invoice, but not the right amount.
    near = Decimal(str(settings.payment_near_amount_pct)) / 100
    for inv in unmatched():
        pool = candidates(inv)
        group = [t for t in pool if inv.number in names[t.id]]
        if not group:
            close = [
                t for t in pool if not names[t.id] and abs(t.amount - inv.total) <= near * inv.total
            ]
            group = close[:1]
        if group:
            match = allocate(inv, group, "wrong_amount")
            match.findings.append(
                _finding(inv, match, f"Paid {match.paid} against an invoice total of {inv.total}")
            )

    for inv in invoices:
        match = result[inv.id]
        if match.txns and all(t.date < inv.date for t in match.txns):
            first = min(t.date for t in match.txns)
            match.findings.append(
                Finding(
                    code="DATE_SUSPECT",
                    severity="warn",
                    message=f"Paid on {first}, before the invoice date {inv.date}",
                    evidence={"invoice_date": inv.date.isoformat(), "paid_on": first.isoformat()},
                    source="matcher",
                )
            )
    return result
