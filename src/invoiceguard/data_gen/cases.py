"""Build one invoice of each planted case, with its GSTR-2B rows and right answer.

Every function starts from a clean invoice (register line + identical 2B row)
and changes exactly what its case describes. The answer's money amounts that
depend on earlier payouts are filled in later by the generator.
"""

import itertools
import random
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from invoiceguard.config import RateTable
from invoiceguard.data_gen.numbers import SEEN_TYPOS, UNSEEN_TYPOS, apply_typo
from invoiceguard.data_gen.truth import CASE_ANSWERS, CaseType, TrueStatus, Variant
from invoiceguard.data_gen.vendors import VendorProfile
from invoiceguard.domain import (
    Action,
    BatchInfo,
    Buyer,
    DocType,
    Gstr2bRow,
    PurchaseInvoice,
    percent_of,
    rupees,
    tax_split,
)
from invoiceguard.rules.gstin import CHARSET, make_gstin
from invoiceguard.settings import DataGenSettings

LAST_SAFE_DAY = 28  # every month has a 28th
UPCOMING_NUMBERS = 300  # a typo must not equal any number the vendor issues later either
CREDIT_NOTE_PCT = (10, 30)  # a credit note takes back 10-30% of the invoice
SPLIT_MIN_PART_PCT = 20  # no part of a split is smaller than 20% of the whole
SPLIT_DATE_GAP_DAYS = (1, 5)


@dataclass
class Context:
    """Everything a case needs to build an invoice for one batch."""

    rng: random.Random
    cfg: DataGenSettings
    rates: RateTable
    buyer: Buyer
    info: BatchInfo
    _ids: Iterator[int] = field(default_factory=itertools.count)

    def temp_id(self, kind: str) -> str:
        """Placeholder id; final ids are given after sorting, so ids don't reveal cases."""
        return f"tmp-{kind}-{next(self._ids):05d}"

    @property
    def period_start(self) -> date:
        year, month = (int(part) for part in self.info.return_period.split("-"))
        return date(year, month, 1)


@dataclass
class Draft:
    """An invoice being built, its 2B rows and its right answer."""

    invoice: PurchaseInvoice
    rows: list[Gstr2bRow]
    case: CaseType
    variant: Variant
    detail: str
    status: TrueStatus
    action: Action
    hold_paise: int = 0
    itc_at_risk_paise: int = 0
    related_id: str | None = None


# --- the clean invoice every case starts from ------------------------------


def _taxable(ctx: Context, minimum_rupees: int) -> int:
    buckets = ctx.cfg.taxable_buckets
    lo, hi, _ = ctx.rng.choices(buckets, weights=[w for _, _, w in buckets])[0]
    whole = max(ctx.rng.randint(lo, hi), minimum_rupees)
    return rupees(whole) + ctx.rng.randint(0, 99)


def _hsn(ctx: Context, on: date, min_rate: Decimal | None) -> tuple[str, Decimal]:
    codes = ctx.rates.verified_codes_on(on)
    options = [(c, ctx.rates.rate_for(c, on)) for c in codes]
    usable = [(c, r) for c, r in options if r is not None and (min_rate is None or r >= min_rate)]
    if not usable:
        raise ValueError(f"no verified HSN code with rate >= {min_rate} on {on}")
    return ctx.rng.choice(usable)


def _row_like(ctx: Context, inv: PurchaseInvoice) -> Gstr2bRow:
    """The 2B row a supplier reports for an invoice, identical to the books."""
    return Gstr2bRow(
        row_id=ctx.temp_id("row"),
        batch=inv.batch,
        return_period=ctx.info.return_period,
        supplier_gstin=inv.supplier_gstin,
        doc_type=DocType.INVOICE,
        invoice_number=inv.invoice_number,
        invoice_date=inv.invoice_date,
        place_of_supply=inv.place_of_supply,
        taxable_paise=inv.taxable_paise,
        cgst_paise=inv.cgst_paise,
        sgst_paise=inv.sgst_paise,
        igst_paise=inv.igst_paise,
    )


def _intra(ctx: Context, profile: VendorProfile) -> bool:
    return profile.vendor.state_code == ctx.buyer.state_code


def new_invoice(
    ctx: Context,
    profile: VendorProfile,
    min_taxable_rupees: int = 0,
    min_rate: Decimal | None = None,
) -> tuple[PurchaseInvoice, Gstr2bRow]:
    on = ctx.period_start.replace(day=ctx.rng.randint(1, LAST_SAFE_DAY))
    fixed = profile.fixed_price
    rate = ctx.rates.rate_for(fixed.hsn, on) if fixed else None
    if (
        fixed is not None
        and rate is not None
        and fixed.taxable_paise >= rupees(min_taxable_rupees)
        and (min_rate is None or rate >= min_rate)
    ):
        hsn, taxable = fixed.hsn, fixed.taxable_paise  # a delivery under the contract
    else:
        hsn, rate = _hsn(ctx, on, min_rate)
        taxable = _taxable(ctx, min_taxable_rupees)
    cgst, sgst, igst = tax_split(taxable, rate, _intra(ctx, profile))
    invoice = PurchaseInvoice(
        invoice_id=ctx.temp_id("inv"),
        batch=ctx.info.batch,
        vendor_id=profile.vendor.vendor_id,
        supplier_gstin=profile.vendor.gstin,
        invoice_number=profile.new_number(ctx.info.return_period),
        invoice_date=on,
        place_of_supply=ctx.buyer.state_code,
        hsn=hsn,
        taxable_paise=taxable,
        cgst_paise=cgst,
        sgst_paise=sgst,
        igst_paise=igst,
        total_paise=taxable + cgst + sgst + igst,
    )
    return invoice, _row_like(ctx, invoice)


def _draft(
    invoice: PurchaseInvoice,
    rows: list[Gstr2bRow],
    case: CaseType,
    variant: Variant,
    detail: str,
) -> Draft:
    status, action = CASE_ANSWERS[case]
    return Draft(invoice, rows, case, variant, detail, status, action)


def _hold_all_gst(draft: Draft) -> Draft:
    draft.hold_paise = draft.invoice.tax_paise
    draft.itc_at_risk_paise = draft.invoice.tax_paise
    return draft


# --- one function per planted case ------------------------------------------


def clean(ctx: Context, profile: VendorProfile) -> Draft:
    invoice, row = new_invoice(ctx, profile)
    return _draft(invoice, [row], CaseType.CLEAN, Variant.SEEN, "clean")


def missing_2b(ctx: Context, profile: VendorProfile) -> Draft:
    """The supplier filed GSTR-1 but left this invoice out, so it isn't in 2B.

    It has one form only: whatever the reason, the agent sees the same thing.
    """
    invoice, _ = new_invoice(ctx, profile)
    draft = _draft(invoice, [], CaseType.MISSING_2B, Variant.SEEN, "left_out_of_gstr1")
    return _hold_all_gst(draft)


def gstr1_not_3b(ctx: Context, profile: VendorProfile, variant: Variant) -> Draft:
    """In 2B, but the supplier hasn't filed GSTR-3B (Rule 37A exposure).

    The vendor's filing record is set by the generator, since it covers every
    invoice of that vendor in the period.
    """
    invoice, row = new_invoice(ctx, profile)
    detail = "3b_not_filed" if variant is Variant.SEEN else "3b_filed_after_run_date"
    return _hold_all_gst(_draft(invoice, [row], CaseType.GSTR1_NOT_3B, variant, detail))


def invoice_number_typo(ctx: Context, profile: VendorProfile, variant: Variant) -> Draft:
    """The buyer's clerk typed the number wrong; 2B has the supplier's real number."""
    invoice, row = new_invoice(ctx, profile)
    typos = SEEN_TYPOS if variant is Variant.SEEN else UNSEEN_TYPOS
    taken = profile.issued | profile.upcoming(ctx.info.return_period, UPCOMING_NUMBERS)
    typed, name = apply_typo(invoice.invoice_number, ctx.rng, typos, taken)
    booked = invoice.model_copy(update={"invoice_number": typed})
    return _draft(booked, [row], CaseType.INVOICE_NUMBER_TYPO, variant, name)


def rounding_gap(ctx: Context, profile: VendorProfile, variant: Variant) -> Draft:
    """2B differs from the books by 1..10 rupees: still the same invoice."""
    invoice, row = new_invoice(ctx, profile)
    gap = ctx.rng.randint(rupees(1), rupees(ctx.cfg.rounding_gap_max)) * ctx.rng.choice((1, -1))
    if variant is Variant.SEEN:
        # The taxable value differs; the supplier's tax follows its own taxable value.
        taxable = row.taxable_paise + gap
        rate = ctx.rates.rate_for(invoice.hsn, invoice.invoice_date)
        assert rate is not None  # the invoice was built from a known code
        cgst, sgst, igst = tax_split(taxable, rate, _intra(ctx, profile))
        changes = {
            "taxable_paise": taxable,
            "cgst_paise": cgst,
            "sgst_paise": sgst,
            "igst_paise": igst,
        }
        detail = "taxable_gap"
    else:
        # Only the tax differs, spread across the tax heads.
        if _intra(ctx, profile):
            half = gap // 2
            changes = {
                "cgst_paise": row.cgst_paise + half,
                "sgst_paise": row.sgst_paise + gap - half,
            }
        else:
            changes = {"igst_paise": row.igst_paise + gap}
        detail = "tax_gap"
    return _draft(invoice, [row.model_copy(update=changes)], CaseType.ROUNDING_GAP, variant, detail)


def _set_tax(row: Gstr2bRow, tax: int, intra: bool) -> Gstr2bRow:
    if intra:
        return row.model_copy(update={"cgst_paise": tax // 2, "sgst_paise": tax - tax // 2})
    return row.model_copy(update={"igst_paise": tax})


def tax_mismatch(ctx: Context, profile: VendorProfile, variant: Variant) -> Draft:
    """2B shows less tax than the invoice: only that much credit is available."""
    codes = ctx.rates.verified_codes_on(ctx.period_start)
    rates_now = sorted({r for c in codes if (r := ctx.rates.rate_for(c, ctx.period_start))})
    # Bill at the highest rate, so the seen form can report a lower one.
    invoice, row = new_invoice(
        ctx, profile, ctx.cfg.tax_mismatch_min_taxable, min_rate=rates_now[-1]
    )
    intra = _intra(ctx, profile)
    if variant is Variant.SEEN:
        reported = sum(tax_split(row.taxable_paise, rates_now[0], intra))
        detail = "lower_rate_in_2b"
    else:
        short = rupees(ctx.rng.randint(ctx.cfg.tax_short_min, ctx.cfg.tax_short_max))
        reported = invoice.tax_paise - short
        detail = "tax_short_in_2b"
    draft = _draft(
        invoice, [_set_tax(row, reported, intra)], CaseType.TAX_MISMATCH, variant, detail
    )
    draft.hold_paise = invoice.tax_paise - reported
    draft.itc_at_risk_paise = draft.hold_paise
    return draft


def _bad_check_character(gstin: str, rng: random.Random) -> str:
    wrong = [c for c in CHARSET if c != gstin[14]]
    return gstin[:14] + rng.choice(wrong)


def wrong_gstin(
    ctx: Context, profile: VendorProfile, variant: Variant, others: list[VendorProfile]
) -> Draft:
    """The books carry the wrong GSTIN for this vendor; 2B has the real one."""
    invoice, row = new_invoice(ctx, profile)
    real = profile.vendor.gstin
    if variant is Variant.SEEN:
        detail = ctx.rng.choice(("bad_check_character", "other_vendors_gstin"))
        if detail == "bad_check_character":
            booked_gstin = _bad_check_character(real, ctx.rng)
        else:
            booked_gstin = ctx.rng.choice(others).vendor.gstin
    else:
        # Same PAN, another registration number: passes the checksum, but it isn't this vendor.
        detail = "unregistered_entity_gstin"
        booked_gstin = make_gstin(real[:2], real[2:12], entity="2")
    booked = invoice.model_copy(update={"supplier_gstin": booked_gstin})
    draft = _draft(booked, [row], CaseType.WRONG_GSTIN, variant, detail)
    draft.itc_at_risk_paise = invoice.tax_paise
    return draft


def _cut(ctx: Context, taxable: int, parts: int) -> list[int]:
    """Split a taxable value into `parts` whole-rupee pieces, none too small."""
    floor = taxable * SPLIT_MIN_PART_PCT // 100
    while True:
        cuts = sorted(rupees(ctx.rng.randint(1, taxable // 100 - 1)) for _ in range(parts - 1))
        pieces = [b - a for a, b in itertools.pairwise([0, *cuts, taxable])]
        if min(pieces) >= floor:
            return pieces


def split_or_credit_note(ctx: Context, profile: VendorProfile, variant: Variant) -> Draft:
    """Booked as one invoice; 2B shows it split, or shows a credit note against it."""
    invoice, row = new_invoice(ctx, profile, ctx.cfg.split_min_taxable)
    seen_forms = ("split_in_two", "credit_note")
    unseen_forms = ("split_in_three", "split_parts_dated_apart")
    detail = ctx.rng.choice(seen_forms if variant is Variant.SEEN else unseen_forms)
    rate = ctx.rates.rate_for(invoice.hsn, invoice.invoice_date)
    assert rate is not None
    intra = _intra(ctx, profile)

    if detail == "credit_note":
        pct = ctx.rng.randint(*CREDIT_NOTE_PCT)
        note_taxable = percent_of(invoice.taxable_paise, Decimal(pct))
        cgst, sgst, igst = tax_split(note_taxable, rate, intra)
        note = replace_row(
            row,
            row_id=ctx.temp_id("row"),
            doc_type=DocType.CREDIT_NOTE,
            invoice_number=profile.new_credit_note_number(ctx.info.return_period),
            original_invoice_number=invoice.invoice_number,
            taxable_paise=note_taxable,
            cgst_paise=cgst,
            sgst_paise=sgst,
            igst_paise=igst,
        )
        draft = _draft(invoice, [row, note], CaseType.SPLIT_OR_CREDIT_NOTE, variant, detail)
        draft.status, draft.action = TrueStatus.CREDIT_NOTE, Action.ESCALATE
        draft.itc_at_risk_paise = note.tax_paise
        return draft

    parts = 3 if detail == "split_in_three" else 2
    rows = []
    for i, piece in enumerate(_cut(ctx, invoice.taxable_paise, parts)):
        cgst, sgst, igst = tax_split(piece, rate, intra)
        number = invoice.invoice_number if i == 0 else profile.new_number(ctx.info.return_period)
        on = invoice.invoice_date
        if detail == "split_parts_dated_apart" and i > 0:
            gap = ctx.rng.randint(*SPLIT_DATE_GAP_DAYS)
            on = on.replace(day=min(on.day + gap, LAST_SAFE_DAY))
        rows.append(
            replace_row(
                row,
                row_id=ctx.temp_id("row") if i else row.row_id,
                invoice_number=number,
                invoice_date=on,
                taxable_paise=piece,
                cgst_paise=cgst,
                sgst_paise=sgst,
                igst_paise=igst,
            )
        )
    return _draft(invoice, rows, CaseType.SPLIT_OR_CREDIT_NOTE, variant, detail)


def replace_row(row: Gstr2bRow, **changes: object) -> Gstr2bRow:
    """A copy of a 2B row with some fields changed (validated again)."""
    return Gstr2bRow.model_validate({**row.model_dump(), **changes})


def duplicate_in_batch(ctx: Context, original: Draft) -> Draft:
    """The same invoice entered twice in this batch's books."""
    copy = original.invoice.model_copy(update={"invoice_id": ctx.temp_id("inv")})
    draft = _draft(copy, [], CaseType.DUPLICATE, Variant.SEEN, "entered_twice")
    draft.related_id = original.invoice.invoice_id
    return draft


def duplicate_from_earlier(ctx: Context, original: PurchaseInvoice) -> Draft:
    """An invoice already paid in an earlier run, entered again in this batch."""
    copy = original.model_copy(update={"invoice_id": ctx.temp_id("inv"), "batch": ctx.info.batch})
    draft = _draft(copy, [], CaseType.DUPLICATE, Variant.UNSEEN, "paid_in_earlier_run")
    draft.related_id = original.invoice_id
    return draft
