"""Generate the whole synthetic dataset from one seed (PLAN.md, Part 4.2).

Same seed and settings -> byte-identical files. Batch order matters: a later
batch can re-enter an invoice that an earlier run already paid.
"""

import hashlib
import itertools
import random
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from faker import Faker

from invoiceguard.config import RateTable, load_state_codes
from invoiceguard.data_gen import cases
from invoiceguard.data_gen.cases import Context, Draft
from invoiceguard.data_gen.files import (
    BatchData,
    truth_path,
    write_batch,
    write_csv,
    write_json,
)
from invoiceguard.data_gen.truth import CaseType, GroundTruth, Gstr2bOnlyTruth, Variant
from invoiceguard.data_gen.vendors import FixedPrice, VendorProfile, make_buyer, make_vendors
from invoiceguard.domain import (
    Action,
    BatchInfo,
    Buyer,
    Gstr2bRow,
    PriorPayout,
    PurchaseInvoice,
    SupplierFiling,
    Vendor,
    rupees,
)
from invoiceguard.settings import DataGenSettings

RUN_DAY = 25  # the payables run happens on the 25th of the month after the period
GSTR1_DAY = 11  # suppliers file GSTR-1 by the 11th ...
GSTR3B_DAY = 20  # ... and GSTR-3B by the 20th of the next month
LATE_3B_DAYS = (3, 40)  # unseen form: GSTR-3B filed this many days after the run
ADVANCE_PCT = (10, 50)  # an advance is 10-50% of the taxable value
ADVANCE_DELAY_DAYS = (1, 10)
NO_UNSEEN_FORM = frozenset({CaseType.CLEAN, CaseType.MISSING_2B})
CONTRACT_MAX_RUPEES = 100_000  # a contract price is drawn up to this
LAST_SAFE_DAY = 28


def _next_month(period: str, day: int) -> date:
    year, month = (int(part) for part in period.split("-"))
    return date(year + month // 12, month % 12 + 1, day)


def _period_of(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def _round_half_up(value: float) -> int:
    return int(Decimal(str(value)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def case_counts(n: int, shares: dict[str, float]) -> dict[CaseType, int]:
    """Exact counts per case that add up to `n` (largest remainder method)."""
    names = {case.value for case in CaseType}
    if set(shares) != names:
        raise ValueError(f"case_shares must name exactly these cases: {sorted(names)}")
    exact = {case: n * shares[case.value] for case in CaseType}
    counts = {case: int(value) for case, value in exact.items()}
    by_remainder = sorted(CaseType, key=lambda case: exact[case] - counts[case], reverse=True)
    for case in by_remainder[: n - sum(counts.values())]:
        counts[case] += 1
    return counts


def unseen_count(case: CaseType, count: int, unseen_share: float, heldout: bool) -> int:
    if not heldout or case in NO_UNSEEN_FORM:
        return 0
    return _round_half_up(count * unseen_share)


@dataclass(frozen=True)
class BatchResult:
    data: BatchData
    labels: list[GroundTruth]
    gstr2b_only: list[Gstr2bOnlyTruth]
    clean_invoices: list[PurchaseInvoice]  # candidates for re-entry in a later batch


class _BatchBuilder:
    """Builds one batch: plans the case mix, builds drafts, then fixes ids and answers."""

    def __init__(
        self,
        ctx: Context,
        profiles: list[VendorProfile],
        earlier_clean: list[PurchaseInvoice],
    ) -> None:
        self.ctx = ctx
        self.rng = ctx.rng
        self.cfg = ctx.cfg
        self.profiles = profiles
        self.earlier_clean = earlier_clean
        self.counts = case_counts(self.cfg.invoices_per_batch, self.cfg.case_shares)
        self.non_filers = self.rng.sample(profiles, self.cfg.non_3b_vendors_per_batch)
        self.regular = [p for p in profiles if p not in self.non_filers]
        self.contract = [p for p in self.regular if p.fixed_price]
        self.open_market = [p for p in self.regular if not p.fixed_price]
        self.drafts: list[Draft] = []
        self.payouts: list[PriorPayout] = []

    def _unseen(self, case: CaseType) -> int:
        return unseen_count(case, self.counts[case], self.cfg.unseen_share, self.ctx.info.heldout)

    def _vendor(self) -> VendorProfile:
        """A vendor in good standing; contract vendors get `fixed_price_share` of invoices."""
        if self.contract and self.rng.random() < self.cfg.fixed_price_share:
            return self.rng.choice(self.contract)
        return self.rng.choice(self.open_market or self.regular)

    def build(self) -> BatchResult:
        self._plant_cases()
        self._plant_duplicates()
        self._pay_advances()
        # A contract delivery the buyer never booked: same amount as the vendor's
        # other invoices, so "find the row with the same amount" can pick the wrong one.
        n_contract = self.cfg.gstr2b_only_fixed_price if self.contract else 0
        vendors = [self.rng.choice(self.contract) for _ in range(n_contract)]
        vendors += [self._vendor() for _ in range(self.cfg.gstr2b_only_rows - n_contract)]
        only_rows = [cases.new_invoice(self.ctx, v)[1] for v in vendors]
        return self._finish(only_rows)

    def _plant_cases(self) -> None:
        plan: list[tuple[CaseType, Variant]] = []
        for case in CaseType:
            if case is CaseType.DUPLICATE:
                continue  # built from other invoices, after them
            unseen = self._unseen(case)
            plan += [(case, Variant.UNSEEN)] * unseen + [(case, Variant.SEEN)] * (
                self.counts[case] - unseen
            )
        self.rng.shuffle(plan)

        # Filing status is per vendor, so one non-filer takes all the unseen
        # GSTR-3B invoices (filed after the run) and the rest take the seen ones.
        has_unseen_3b = self._unseen(CaseType.GSTR1_NOT_3B) > 0
        seen_filers = self.non_filers[:-1] if has_unseen_3b else self.non_filers
        next_seen_filer = itertools.cycle(seen_filers)

        for case, variant in plan:
            if case is CaseType.GSTR1_NOT_3B:
                profile = (
                    self.non_filers[-1] if variant is Variant.UNSEEN else next(next_seen_filer)
                )
                self.drafts.append(cases.gstr1_not_3b(self.ctx, profile, variant))
                continue
            self.drafts.append(self._one(case, variant, self._vendor()))

    def _one(self, case: CaseType, variant: Variant, profile: VendorProfile) -> Draft:
        ctx = self.ctx
        if case is CaseType.CLEAN:
            return cases.clean(ctx, profile)
        if case is CaseType.MISSING_2B:
            return cases.missing_2b(ctx, profile)
        if case is CaseType.INVOICE_NUMBER_TYPO:
            return cases.invoice_number_typo(ctx, profile, variant)
        if case is CaseType.ROUNDING_GAP:
            return cases.rounding_gap(ctx, profile, variant)
        if case is CaseType.TAX_MISMATCH:
            return cases.tax_mismatch(ctx, profile, variant)
        if case is CaseType.WRONG_GSTIN:
            others = [p for p in self.regular if p is not profile]
            return cases.wrong_gstin(ctx, profile, variant, others)
        if case is CaseType.SPLIT_OR_CREDIT_NOTE:
            return cases.split_or_credit_note(ctx, profile, variant)
        raise ValueError(f"no builder for {case}")

    def _plant_duplicates(self) -> None:
        unseen = self._unseen(CaseType.DUPLICATE)
        clean = [d for d in self.drafts if d.case is CaseType.CLEAN]
        for original in self.rng.sample(clean, self.counts[CaseType.DUPLICATE] - unseen):
            self.drafts.append(cases.duplicate_in_batch(self.ctx, original))
        # Only from vendors in good standing this period, so the re-entered
        # invoice carries one problem (the duplicate) and nothing else.
        regular_ids = {p.vendor.vendor_id for p in self.regular}
        candidates = [inv for inv in self.earlier_clean if inv.vendor_id in regular_ids]
        if unseen > len(candidates):
            raise ValueError("not enough earlier invoices to re-enter as duplicates")
        for earlier in self.rng.sample(candidates, unseen):
            self.drafts.append(cases.duplicate_from_earlier(self.ctx, earlier))
            self.payouts.append(
                PriorPayout(
                    payout_id=self.ctx.temp_id("pay"),
                    batch=self.ctx.info.batch,
                    vendor_id=earlier.vendor_id,
                    invoice_number=earlier.invoice_number,
                    amount_paise=earlier.total_paise,
                    paid_on=_next_month(_period_of(earlier.invoice_date), RUN_DAY),
                )
            )

    def _duplicate_keys(self) -> set[tuple[str, str]]:
        return {
            (d.invoice.vendor_id, d.invoice.invoice_number)
            for d in self.drafts
            if d.case is CaseType.DUPLICATE
        }

    def _pay_advances(self) -> None:
        """Some invoices already had part of the taxable value paid in advance."""
        dup_keys = self._duplicate_keys()
        eligible = [
            d
            for d in self.drafts
            if (d.invoice.vendor_id, d.invoice.invoice_number) not in dup_keys
        ]
        k = _round_half_up(len(eligible) * self.cfg.prior_payout_share)
        for draft in self.rng.sample(eligible, k):
            inv = draft.invoice
            whole_rupees = inv.taxable_paise * self.rng.randint(*ADVANCE_PCT) // 100 // 100
            self.payouts.append(
                PriorPayout(
                    payout_id=self.ctx.temp_id("pay"),
                    batch=self.ctx.info.batch,
                    vendor_id=inv.vendor_id,
                    invoice_number=inv.invoice_number,
                    amount_paise=max(whole_rupees, 1) * 100,
                    paid_on=inv.invoice_date
                    + timedelta(days=self.rng.randint(*ADVANCE_DELAY_DAYS)),
                )
            )

    def _filings(self) -> list[SupplierFiling]:
        info = self.ctx.info
        has_unseen_3b = self._unseen(CaseType.GSTR1_NOT_3B) > 0
        filings = []
        for profile in sorted(self.profiles, key=lambda p: p.vendor.vendor_id):
            gstr3b: date | None = _next_month(info.return_period, GSTR3B_DAY)
            if profile in self.non_filers:
                gstr3b = None
                if has_unseen_3b and profile is self.non_filers[-1]:
                    gstr3b = info.as_of + timedelta(days=self.rng.randint(*LATE_3B_DAYS))
            filings.append(
                SupplierFiling(
                    batch=info.batch,
                    supplier_gstin=profile.vendor.gstin,
                    return_period=info.return_period,
                    gstr1_filed_on=_next_month(info.return_period, GSTR1_DAY),
                    gstr3b_filed_on=gstr3b,
                )
            )
        return filings

    def _finish(self, only_rows: list[Gstr2bRow]) -> BatchResult:
        """Give final ids in a sorted order (so ids reveal nothing) and work out the answers."""
        b = self.ctx.info.batch
        drafts = sorted(
            self.drafts,
            key=lambda d: (
                d.invoice.invoice_date,
                d.invoice.vendor_id,
                d.invoice.invoice_number,
                d.invoice.invoice_id,
            ),
        )
        inv_ids = {d.invoice.invoice_id: f"b{b}-i{i:04d}" for i, d in enumerate(drafts, 1)}

        rows = sorted(
            [row for d in drafts for row in d.rows] + only_rows,
            key=lambda r: (r.supplier_gstin, r.invoice_date, r.invoice_number, r.row_id),
        )
        row_ids = {r.row_id: f"b{b}-r{i:04d}" for i, r in enumerate(rows, 1)}

        payouts = sorted(self.payouts, key=lambda p: (p.paid_on, p.vendor_id, p.invoice_number))
        payouts = [
            p.model_copy(update={"payout_id": f"pay-b{b}-{i:03d}"})
            for i, p in enumerate(payouts, 1)
        ]
        paid: dict[tuple[str, str], int] = defaultdict(int)
        for p in payouts:
            paid[(p.vendor_id, p.invoice_number)] += p.amount_paise

        labels = [self._label(d, inv_ids, row_ids, paid) for d in drafts]
        register = [
            d.invoice.model_copy(update={"invoice_id": inv_ids[d.invoice.invoice_id]})
            for d in drafts
        ]
        dup_keys = self._duplicate_keys()
        data = BatchData(
            info=self.ctx.info,
            buyer=self.ctx.buyer,
            vendors=[p.vendor for p in self.profiles],
            register=register,
            gstr2b=[r.model_copy(update={"row_id": row_ids[r.row_id]}) for r in rows],
            filings=self._filings(),
            prior_payouts=payouts,
        )
        return BatchResult(
            data=data,
            labels=labels,
            gstr2b_only=[Gstr2bOnlyTruth(row_id=row_ids[r.row_id], batch=b) for r in only_rows],
            clean_invoices=[
                inv
                for inv, label in zip(register, labels, strict=True)
                if label.case_type is CaseType.CLEAN
                and (inv.vendor_id, inv.invoice_number) not in dup_keys
            ],
        )

    def _label(
        self,
        d: Draft,
        inv_ids: dict[str, str],
        row_ids: dict[str, str],
        paid: dict[tuple[str, str], int],
    ) -> GroundTruth:
        outstanding = d.invoice.total_paise - paid[(d.invoice.vendor_id, d.invoice.invoice_number)]
        if d.action is Action.RELEASE_FULL:
            release = outstanding
        elif d.action is Action.RELEASE_WITH_GST_HOLD:
            release = max(0, outstanding - d.hold_paise)
        else:
            release = 0
        related = inv_ids.get(d.related_id, d.related_id) if d.related_id else None
        return GroundTruth(
            invoice_id=inv_ids[d.invoice.invoice_id],
            batch=self.ctx.info.batch,
            case_type=d.case,
            variant=d.variant,
            detail=d.detail,
            related_invoice_id=related,
            true_row_ids=tuple(row_ids[r.row_id] for r in d.rows),
            correct_status=d.status,
            correct_action=d.action,
            correct_hold_paise=d.hold_paise,
            correct_release_paise=max(release, 0),
            itc_at_risk_paise=d.itc_at_risk_paise,
        )


def _summary(result: BatchResult) -> dict[str, Any]:
    cases_seen: dict[str, dict[str, int]] = {}
    for label in result.labels:
        by_variant = cases_seen.setdefault(label.case_type.value, {"seen": 0, "unseen": 0})
        by_variant[label.variant.value] += 1
    info = result.data.info
    return {
        "return_period": info.return_period,
        "as_of": info.as_of.isoformat(),
        "heldout": info.heldout,
        "invoices": len(result.data.register),
        "gstr2b_rows": len(result.data.gstr2b),
        "gstr2b_only_rows": len(result.gstr2b_only),
        "prior_payouts": len(result.data.prior_payouts),
        "cases": cases_seen,
        "total_paise": sum(i.total_paise for i in result.data.register),
        "itc_at_risk_paise": sum(label.itc_at_risk_paise for label in result.labels),
    }


def _file_hashes(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file() and path.name != "manifest.json"
    }


def _stable_codes(cfg: DataGenSettings, rates: RateTable) -> list[str]:
    """Verified codes whose rate is the same on every day of every period."""
    months = [tuple(int(part) for part in p.split("-")) for p in cfg.periods]
    days = [date(year, month, d) for year, month in months for d in (1, LAST_SAFE_DAY)]
    verified = set.intersection(*(set(rates.verified_codes_on(day)) for day in days))
    return sorted(c for c in verified if len({rates.rate_for(c, day) for day in days}) == 1)


def _give_contracts(
    rng: random.Random, cfg: DataGenSettings, rates: RateTable, profiles: list[VendorProfile]
) -> None:
    """Put a few vendors on a fixed-price supply contract for the whole dataset."""
    if not cfg.fixed_price_vendors:
        return
    codes = _stable_codes(cfg, rates)
    if not codes:
        raise ValueError("no HSN code has a stable verified rate across the periods")
    floor = max(cfg.split_min_taxable, cfg.tax_mismatch_min_taxable)
    for profile in rng.sample(profiles, cfg.fixed_price_vendors):
        taxable = rupees(rng.randint(floor, CONTRACT_MAX_RUPEES)) + rng.randint(0, 99)
        profile.fixed_price = FixedPrice(hsn=rng.choice(codes), taxable_paise=taxable)


def generate_dataset(cfg: DataGenSettings, rates: RateTable, out: Path) -> dict[str, Any]:
    """Write every batch, the truth files and a manifest to `out`; return the manifest."""
    known_states = load_state_codes()
    unknown = sorted({cfg.buyer_state, *cfg.other_states} - known_states)
    if unknown:
        raise ValueError(f"unknown state codes in data_gen settings: {unknown}")

    rng = random.Random(cfg.seed)
    fake = Faker("en_IN")
    fake.seed_instance(cfg.seed)
    buyer: Buyer = make_buyer(rng, cfg.buyer_state)
    others = [s for s in cfg.other_states if s != cfg.buyer_state]
    profiles = make_vendors(
        rng, fake, cfg.n_vendors, cfg.buyer_state, others, cfg.intra_state_share
    )
    _give_contracts(rng, cfg, rates, profiles)

    batches: dict[str, Any] = {}
    earlier_clean: list[PurchaseInvoice] = []
    for batch, period in enumerate(cfg.periods, start=1):
        info = BatchInfo(
            batch=batch,
            return_period=period,
            as_of=_next_month(period, RUN_DAY),
            heldout=batch == cfg.heldout_batch,
        )
        ctx = Context(rng=rng, cfg=cfg, rates=rates, buyer=buyer, info=info)
        result = _BatchBuilder(ctx, profiles, earlier_clean).build()
        write_batch(out, result.data)
        write_csv(truth_path(out, batch, "labels"), GroundTruth, result.labels)
        write_csv(truth_path(out, batch, "gstr2b_only"), Gstr2bOnlyTruth, result.gstr2b_only)
        batches[str(batch)] = _summary(result)
        earlier_clean += result.clean_invoices

    write_json(out / "buyer.json", buyer.model_dump(mode="json"))
    write_csv(out / "vendors.csv", Vendor, [p.vendor for p in profiles])
    manifest = {
        "seed": cfg.seed,
        "heldout_batch": cfg.heldout_batch,
        "n_vendors": cfg.n_vendors,
        "hsn_rates_used": "VERIFIED rows only",
        "batches": batches,
        "files": _file_hashes(out),
    }
    write_json(out / "manifest.json", manifest)
    return manifest
