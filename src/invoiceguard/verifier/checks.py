"""Code re-checks every model proposal before it counts (PLAN.md, Part 4.5).

The resolver already checked the *shape* of the reply (valid JSON, the right
invoice). The verifier checks the *content* against the stored data. Each check
is a small pure function that returns a `Check`; `verify` runs the ones that
apply to the proposed status. Any failure sends the invoice to a person with
every failed code. A pass is not a payment: the policy, its bounds and a human
approval still come after. Demo, not tax advice.

| Code             | Fails when                                                          |
|------------------|---------------------------------------------------------------------|
| V_SCHEMA         | there is no valid proposal (the resolver rejected the reply)          |
| V_UNKNOWN_ROW    | a row id (matched or quoted) is not one the invoice was shown         |
| V_ROW_USED       | a row is already matched in this batch, or named twice                |
| V_EVIDENCE       | a quoted value differs from the stored value (made-up evidence)       |
| V_GSTIN_CHECKSUM | the invoice's or a row's GSTIN fails the check character              |
| V_GSTIN_VENDOR   | a GSTIN is not the vendor's                                           |
| V_TOTALS         | the rows don't add up to the invoice for the status claimed           |
| V_RATE           | a row's tax is not the HSN rate in force on the invoice date          |
| V_SPLIT          | IGST vs CGST + SGST doesn't fit the vendor's state and the supply     |
| V_NUMBER         | a matched row's number is neither the invoice's nor a likely typo     |
| V_FACTS          | the facts behind the status are false (3B filed, booked before, ...) |
| V_CONFIDENCE     | confidence is below the threshold in settings.yaml                    |

V_NUMBER and V_FACTS are additions to the plan. Without V_FACTS, "matched" for a
supplier who never filed GSTR-3B would pass every other check and release GST.
Without V_NUMBER, a contract vendor's other delivery (same amount, other number)
would pass as this invoice's row: found by testing wrong rows on batches 1-2.
The same-date rule in V_NUMBER and the credit-note rule in V_FACTS were added on
23 Dec 2026, after the final test (docs/evaluation.md).
"""

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from functools import cached_property

from invoiceguard.agent.proposal import (
    Evidence,
    EvidenceField,
    ProposedStatus,
    ResolverProposal,
    to_invoice_status,
)
from invoiceguard.config import RateTable
from invoiceguard.data_gen.files import BatchData
from invoiceguard.domain import (
    DocType,
    Gstr2bRow,
    InvoiceStatus,
    Paise,
    PurchaseInvoice,
    Record,
    Vendor,
    normalise_invoice_number,
    percent_of,
    rupees,
)
from invoiceguard.rules.gstin import validate_gstin
from invoiceguard.settings import AppSettings

V_SCHEMA = "V_SCHEMA"
V_UNKNOWN_ROW = "V_UNKNOWN_ROW"
V_ROW_USED = "V_ROW_USED"
V_EVIDENCE = "V_EVIDENCE"
V_GSTIN_CHECKSUM = "V_GSTIN_CHECKSUM"
V_GSTIN_VENDOR = "V_GSTIN_VENDOR"
V_TOTALS = "V_TOTALS"
V_RATE = "V_RATE"
V_SPLIT = "V_SPLIT"
V_FACTS = "V_FACTS"
V_NUMBER = "V_NUMBER"
V_CONFIDENCE = "V_CONFIDENCE"
ALL_CODES = (
    V_SCHEMA,
    V_UNKNOWN_ROW,
    V_ROW_USED,
    V_EVIDENCE,
    V_GSTIN_CHECKSUM,
    V_GSTIN_VENDOR,
    V_TOTALS,
    V_RATE,
    V_SPLIT,
    V_NUMBER,
    V_FACTS,
    V_CONFIDENCE,
)

# Statuses that say "these 2B rows are this invoice", so the rows' amounts are checked.
ROW_STATUSES = frozenset(
    {
        ProposedStatus.MATCHED,
        ProposedStatus.SPLIT_MATCH,
        ProposedStatus.CREDIT_NOTE_MATCH,
        ProposedStatus.TAX_MISMATCH,
        ProposedStatus.SUPPLIER_3B_NOT_FILED,
    }
)
# Statuses that release money, so the supplier must have filed GSTR-3B.
NEEDS_3B = frozenset(
    {ProposedStatus.MATCHED, ProposedStatus.SPLIT_MATCH, ProposedStatus.TAX_MISMATCH}
)
# Every status that releases any money, so no credit note may be waiting.
RELEASES = NEEDS_3B | {ProposedStatus.NOT_IN_2B, ProposedStatus.SUPPLIER_3B_NOT_FILED}
NOT_FILED = "not filed"


class Check(Record):
    code: str
    passed: bool
    detail: str = ""


class Verification(Record):
    """The verifier's verdict on one invoice (PLAN.md, Part 4.1)."""

    invoice_id: str
    passed: bool
    checks: tuple[Check, ...]
    final_status: InvoiceStatus  # the proposal's status if passed, else UNRESOLVED

    @property
    def failed_codes(self) -> tuple[str, ...]:
        return tuple(c.code for c in self.checks if not c.passed)


@dataclass(frozen=True)
class Context:
    """The stored facts of one batch, and the settings the checks compare against."""

    data: BatchData
    rates: RateTable
    state_codes: Collection[str]
    tolerance: Paise  # the matcher's rounding tolerance
    min_confidence: float
    lookalike_min_similarity: float = 0.6  # how alike two numbers must be to be a likely typo
    date_tolerance_days: int = 3  # the matcher's: how far apart a split's parts may be dated

    @cached_property
    def _vendors(self) -> dict[str, Vendor]:
        return {v.vendor_id: v for v in self.data.vendors}

    @cached_property
    def _rows(self) -> dict[str, Gstr2bRow]:
        return {r.row_id: r for r in self.data.gstr2b}

    def vendor(self, inv: PurchaseInvoice) -> Vendor:
        return self._vendors[inv.vendor_id]

    def rows(self) -> dict[str, Gstr2bRow]:
        return self._rows


def context_for(
    data: BatchData, cfg: AppSettings, rates: RateTable, state_codes: Collection[str]
) -> Context:
    """A batch's context, with the tolerances from settings.yaml."""
    return Context(
        data=data,
        rates=rates,
        state_codes=state_codes,
        tolerance=rupees(cfg.matcher.amount_tolerance),
        min_confidence=cfg.verifier.min_confidence,
        lookalike_min_similarity=cfg.verifier.lookalike_min_similarity,
        date_tolerance_days=cfg.matcher.date_tolerance_days,
    )


def _ok(code: str, detail: str = "") -> Check:
    return Check(code=code, passed=True, detail=detail)


def _fail(code: str, detail: str) -> Check:
    return Check(code=code, passed=False, detail=detail)


def _first(code: str, problems: Iterable[str]) -> Check:
    found = list(problems)
    return _fail(code, "; ".join(found)) if found else _ok(code)


# --- row ids --------------------------------------------------------------------


def _named_rows(p: ResolverProposal) -> list[str]:
    """Every row id the proposal mentions: matched rows and rows quoted as evidence."""
    return [*p.matched_row_ids, *(e.row_id for e in p.evidence if e.row_id)]


def check_unknown_row(p: ResolverProposal, offered: Collection[str]) -> Check:
    unknown = sorted({r for r in _named_rows(p) if r not in offered})
    return _first(
        V_UNKNOWN_ROW, [f"not shown to the model: {', '.join(unknown)}"] if unknown else []
    )


def check_row_used(p: ResolverProposal, claimed: Collection[str]) -> Check:
    problems = []
    taken = sorted({r for r in p.matched_row_ids if r in claimed})
    if taken:
        problems.append(f"already matched in this batch: {', '.join(taken)}")
    twice = sorted({r for r in p.matched_row_ids if p.matched_row_ids.count(r) > 1})
    if twice:
        problems.append(f"named twice: {', '.join(twice)}")
    return _first(V_ROW_USED, problems)


# --- evidence -------------------------------------------------------------------


def _money(text: str) -> Paise | None:
    cleaned = text.replace("₹", "").replace(",", "").replace("Rs", "").strip()
    try:
        return rupees(Decimal(cleaned))
    except (InvalidOperation, ValueError):
        return None


def _day(text: str) -> date | None:
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        return None


def _same_text(quoted: str, actual: str) -> bool:
    return quoted.strip().upper() == actual.strip().upper()


def _same_money(quoted: str, *actual: Paise) -> bool:
    paise = _money(quoted)
    return paise is not None and paise in actual


def _same_day(quoted: str, actual: date | None) -> bool:
    if actual is None:
        return _same_text(quoted, NOT_FILED)
    return _day(quoted) == actual


def _taxes(x: PurchaseInvoice | Gstr2bRow) -> tuple[Paise, ...]:
    """A quoted "tax" may be the total or one of the heads the tools show."""
    return (x.tax_paise, *(h for h in (x.cgst_paise, x.sgst_paise, x.igst_paise) if h))


def _side_matches(f: EvidenceField, quoted: str, x: PurchaseInvoice | Gstr2bRow) -> bool:
    if f is EvidenceField.INVOICE_NUMBER:
        return _same_text(quoted, x.invoice_number)
    if f is EvidenceField.INVOICE_DATE:
        return _same_day(quoted, x.invoice_date)
    if f is EvidenceField.TAXABLE:
        return _same_money(quoted, x.taxable_paise)
    if f is EvidenceField.TAX:
        return _same_money(quoted, *_taxes(x))
    if f is EvidenceField.SUPPLIER_GSTIN:
        return _same_text(quoted, x.supplier_gstin)
    raise AssertionError(f)  # pragma: no cover


ROW_FIELDS = frozenset(
    {
        EvidenceField.INVOICE_NUMBER,
        EvidenceField.INVOICE_DATE,
        EvidenceField.TAXABLE,
        EvidenceField.TAX,
        EvidenceField.SUPPLIER_GSTIN,
    }
)


def _evidence_problem(ctx: Context, inv: PurchaseInvoice, e: Evidence) -> str | None:
    """Why one quoted value is false, or None when it is the stored value."""
    rows = ctx.rows()
    row = rows.get(e.row_id) if e.row_id else None
    label = f"{e.field.value} ({e.row_id or 'no row'})"
    if e.field in ROW_FIELDS:
        if row is None:
            return f"{label}: needs a 2B row"
        if not _side_matches(e.field, e.invoice_value, inv):
            return f"{label}: invoice value {e.invoice_value!r} is not the stored one"
        if not _side_matches(e.field, e.row_value, row):
            return f"{label}: row value {e.row_value!r} is not the stored one"
        return None
    if e.field is EvidenceField.ORIGINAL_INVOICE_NUMBER:
        if row is None or row.original_invoice_number is None:
            return f"{label}: needs a credit-note row"
        if not _same_text(e.invoice_value, inv.invoice_number):
            return f"{label}: invoice value {e.invoice_value!r} is not the invoice number"
        if not _same_text(e.row_value, row.original_invoice_number):
            return f"{label}: row value {e.row_value!r} is not the stored one"
        return None
    vendor = ctx.vendor(inv)
    if e.field is EvidenceField.GSTR3B_FILED_ON:
        filings = [
            f for f in ctx.data.filings if f.supplier_gstin in {inv.supplier_gstin, vendor.gstin}
        ]
        if not any(_same_day(e.row_value, f.gstr3b_filed_on) for f in filings):
            return f"{label}: {e.row_value!r} is not a stored GSTR-3B filing date"
        context = {
            "",
            inv.supplier_gstin.upper(),
            vendor.gstin.upper(),
            ctx.data.info.as_of.isoformat(),
        }
        if e.invoice_value.strip().upper() not in context:
            return f"{label}: invoice value {e.invoice_value!r} is not this invoice's"
        return None
    assert e.field is EvidenceField.PRIOR_PAYOUT
    payouts = [p for p in ctx.data.prior_payouts if p.vendor_id == vendor.vendor_id]
    real = any(
        _same_text(e.row_value, p.payout_id) or _same_money(e.row_value, p.amount_paise)
        for p in payouts
    )
    if not real:
        return f"{label}: {e.row_value!r} is not a payout made to this vendor"
    if not (
        e.invoice_value.strip() == ""
        or _same_text(e.invoice_value, inv.invoice_number)
        or _same_money(e.invoice_value, inv.total_paise)
    ):
        return f"{label}: invoice value {e.invoice_value!r} is not this invoice's"
    return None


def check_evidence(ctx: Context, inv: PurchaseInvoice, p: ResolverProposal) -> Check:
    problems = [m for e in p.evidence if (m := _evidence_problem(ctx, inv, e))]
    if p.matched_row_ids and not any(e.row_id in p.matched_row_ids for e in p.evidence):
        problems.append("no evidence quotes any of the matched rows")
    return _first(V_EVIDENCE, problems)


# --- GSTINs, amounts, rates, tax heads ------------------------------------------


def check_gstin_checksum(
    ctx: Context, inv: PurchaseInvoice, p: ResolverProposal, rows: list[Gstr2bRow]
) -> Check:
    gstins = [r.supplier_gstin for r in rows]
    if p.proposed_status is not ProposedStatus.WRONG_GSTIN:
        gstins.insert(0, inv.supplier_gstin)
    bad = sorted({g for g in gstins if not validate_gstin(g, ctx.state_codes).valid})
    return _first(V_GSTIN_CHECKSUM, [f"fails the check: {', '.join(bad)}"] if bad else [])


def check_gstin_vendor(
    vendor: Vendor, inv: PurchaseInvoice, p: ResolverProposal, rows: list[Gstr2bRow]
) -> Check:
    problems = [
        f"{r.row_id} is from {r.supplier_gstin}" for r in rows if r.supplier_gstin != vendor.gstin
    ]
    if p.proposed_status is not ProposedStatus.WRONG_GSTIN and inv.supplier_gstin != vendor.gstin:
        problems.insert(0, f"the invoice's GSTIN {inv.supplier_gstin} is not the vendor's")
    return _first(V_GSTIN_VENDOR, problems)


def _near(a: Paise, b: Paise, tolerance: Paise) -> bool:
    return abs(a - b) <= tolerance


def check_totals(
    ctx: Context, inv: PurchaseInvoice, p: ResolverProposal, rows: list[Gstr2bRow]
) -> Check:
    """Do the rows support the status claimed? Amounts within the matcher's tolerance."""
    tol, status = ctx.tolerance, p.proposed_status
    bills = [r for r in rows if r.doc_type is DocType.INVOICE]
    notes = [r for r in rows if r.doc_type is DocType.CREDIT_NOTE]
    taxable = sum(r.taxable_paise for r in bills)
    tax = sum(r.tax_paise for r in bills)
    problems: list[str] = []
    if status is ProposedStatus.NOT_IN_2B:
        if rows:
            problems.append("NOT_IN_2B names rows")
        return _first(V_TOTALS, problems)
    if status is ProposedStatus.CREDIT_NOTE_MATCH:
        if not bills or not notes:
            problems.append("needs the invoice's row and at least one credit-note row")
        wanted = normalise_invoice_number(inv.invoice_number)
        for n in notes:
            if normalise_invoice_number(n.original_invoice_number or "") != wanted:
                problems.append(f"{n.row_id} is a credit note against another invoice")
        if bills and not (
            _near(taxable, inv.taxable_paise, tol) and _near(tax, inv.tax_paise, tol)
        ):
            problems.append("the invoice rows don't add up to the invoice")
        return _first(V_TOTALS, problems)
    if notes:
        problems.append(
            f"credit-note rows for {status.value}: {', '.join(n.row_id for n in notes)}"
        )
    if status is ProposedStatus.SPLIT_MATCH and len(bills) < 2:
        problems.append("a split needs two or more rows")
    if status in {ProposedStatus.MATCHED, ProposedStatus.TAX_MISMATCH} and len(bills) != 1:
        problems.append(f"{status.value} needs exactly one row, got {len(bills)}")
    if status is ProposedStatus.SUPPLIER_3B_NOT_FILED and not bills:
        return _first(V_TOTALS, problems)  # the status rests on the filing, not on rows
    if not _near(taxable, inv.taxable_paise, tol):
        problems.append(f"taxable {taxable} vs the invoice's {inv.taxable_paise} paise")
    if status is ProposedStatus.TAX_MISMATCH:
        if not tax < inv.tax_paise - tol:
            problems.append(f"no tax shortfall: rows {tax} vs the invoice's {inv.tax_paise} paise")
    elif not _near(tax, inv.tax_paise, tol):
        problems.append(f"tax {tax} vs the invoice's {inv.tax_paise} paise")
    return _first(V_TOTALS, problems)


def check_rate(ctx: Context, inv: PurchaseInvoice, rows: list[Gstr2bRow]) -> Check:
    """Each row's tax is the rate in force for the invoice's HSN on the invoice date."""
    rate = ctx.rates.rate_for(inv.hsn, inv.invoice_date)
    if rate is None:
        return _fail(V_RATE, f"no rate for HSN {inv.hsn} on {inv.invoice_date}")
    off = [
        r.row_id
        for r in rows
        if r.doc_type is DocType.INVOICE
        and not _near(r.tax_paise, percent_of(r.taxable_paise, rate), ctx.tolerance)
    ]
    return _first(V_RATE, [f"not taxed at {rate}%: {', '.join(off)}"] if off else [])


def _heads_fit(x: PurchaseInvoice | Gstr2bRow, intra: bool) -> bool:
    if intra:
        return x.igst_paise == 0
    return x.cgst_paise == 0 and x.sgst_paise == 0


def check_split(vendor: Vendor, inv: PurchaseInvoice, rows: list[Gstr2bRow]) -> Check:
    """Within one state: CGST + SGST, no IGST. Between states: IGST only."""
    problems = []
    if not _heads_fit(inv, vendor.state_code == inv.place_of_supply):
        problems.append("the invoice's tax heads don't fit the supply")
    for r in rows:
        if not _heads_fit(r, vendor.state_code == r.place_of_supply):
            problems.append(f"{r.row_id}'s tax heads don't fit the supply")
    return _first(V_SPLIT, problems)


# --- the facts behind a status ----------------------------------------------------


def _filed_3b(ctx: Context, vendor: Vendor) -> bool:
    filing = next((f for f in ctx.data.filings if f.supplier_gstin == vendor.gstin), None)
    return filing is not None and filing.gstr3b_filed_by(ctx.data.info.as_of)


def _similarity(normalised: str, number: str) -> float:
    """How alike two invoice numbers are (0 to 1), as the matcher ranks candidates."""
    return SequenceMatcher(None, normalised, normalise_invoice_number(number)).ratio()


def check_number(ctx: Context, inv: PurchaseInvoice, rows: list[Gstr2bRow]) -> Check:
    """Each matched invoice row has this invoice's number, or a likely typo of it.

    A likely typo: numbers this alike, and not the exact number of another invoice
    this vendor booked (that row is its). When one row stands for the whole invoice
    it must also have the same date and be the only such row: a mistyped number
    doesn't change the date, but a supplier with one fixed price bills the same
    amount again days later. Parts of a split may be dated a few days apart.
    """
    wanted = normalise_invoice_number(inv.invoice_number)
    booked = {
        normalise_invoice_number(i.invoice_number): i.invoice_id
        for i in ctx.data.register
        if i.vendor_id == inv.vendor_id and i.invoice_id != inv.invoice_id
    }
    gstin = ctx.vendor(inv).gstin
    problems = []

    def same_bill(r: Gstr2bRow) -> bool:
        """Same amounts, date and a similar number: could be this invoice, mistyped."""
        return (
            r.doc_type is DocType.INVOICE
            and r.supplier_gstin == gstin
            and _near(r.taxable_paise, inv.taxable_paise, ctx.tolerance)
            and _near(r.tax_paise, inv.tax_paise, ctx.tolerance)
            and r.invoice_date == inv.invoice_date
            and normalise_invoice_number(r.invoice_number) not in booked
            and _similarity(wanted, r.invoice_number) >= ctx.lookalike_min_similarity
        )

    bills = [r for r in rows if r.doc_type is DocType.INVOICE]
    for r in rows:
        number = normalise_invoice_number(r.invoice_number)
        if r.doc_type is not DocType.INVOICE or number == wanted:
            continue
        if number in booked:
            problems.append(f"{r.row_id} is booked invoice {booked[number]}'s number")
        elif not (
            _similarity(wanted, r.invoice_number) >= ctx.lookalike_min_similarity
            and abs((r.invoice_date - inv.invoice_date).days) <= ctx.date_tolerance_days
        ):
            problems.append(f"{r.row_id} has another invoice's number")
        elif len(bills) == 1:
            if r.invoice_date != inv.invoice_date:
                problems.append(f"{r.row_id} has another number and another date")
            twins = [x.row_id for x in ctx.data.gstr2b if x is not r and same_bill(x)]
            if twins:
                problems.append(f"{r.row_id} fits no better than {', '.join(twins)}")
    return _first(V_NUMBER, problems)


def check_facts(
    ctx: Context,
    inv: PurchaseInvoice,
    p: ResolverProposal,
    offered: Collection[str],
    claimed: Collection[str] = (),
) -> Check:
    status, vendor = p.proposed_status, ctx.vendor(inv)
    number = normalise_invoice_number(inv.invoice_number)
    problems: list[str] = []
    if status in NEEDS_3B and not _filed_3b(ctx, vendor):
        problems.append(f"the supplier has not filed GSTR-3B by {ctx.data.info.as_of}")
    if status in RELEASES:
        numbers = {number} | {
            normalise_invoice_number(ctx.rows()[r].invoice_number)
            for r in p.matched_row_ids
            if r in ctx.rows()
        }
        notes = [r.row_id for r in ctx.data.gstr2b if r.is_note_against(vendor.gstin, numbers)]
        if notes:
            problems.append(f"2B has a credit note against it: {', '.join(notes)}")
    if status is ProposedStatus.SUPPLIER_3B_NOT_FILED and _filed_3b(ctx, vendor):
        problems.append("the supplier did file GSTR-3B")
    if status is ProposedStatus.NOT_IN_2B:
        rows = ctx.rows()
        same = [
            r.row_id
            for r in ctx.data.gstr2b
            if r.supplier_gstin == vendor.gstin
            and r.doc_type is DocType.INVOICE
            and normalise_invoice_number(r.invoice_number) == number
        ]
        lookalike = [
            r
            for r in offered
            if r in rows
            and r not in claimed  # a contract vendor's other deliveries share the amount
            and _near(rows[r].taxable_paise, inv.taxable_paise, ctx.tolerance)
            and _near(rows[r].tax_paise, inv.tax_paise, ctx.tolerance)
            and _similarity(number, rows[r].invoice_number) >= ctx.lookalike_min_similarity
            and rows[r].invoice_date == inv.invoice_date  # a typo doesn't change the date
        ]
        if same:
            problems.append(f"2B has this invoice number: {', '.join(same)}")
        if lookalike:
            problems.append(
                "a row shown has the same amounts, date and a similar number: "
                + ", ".join(lookalike)
            )
    if status is ProposedStatus.DUPLICATE:
        booked_before = any(
            i.vendor_id == inv.vendor_id
            and i.invoice_id < inv.invoice_id
            and normalise_invoice_number(i.invoice_number) == number
            for i in ctx.data.register
        )
        paid = sum(
            pp.amount_paise
            for pp in ctx.data.prior_payouts
            if pp.vendor_id == inv.vendor_id
            and normalise_invoice_number(pp.invoice_number) == number
        )
        if not booked_before and paid < inv.total_paise:
            problems.append("not booked before and not paid in full")
    if status is ProposedStatus.WRONG_GSTIN:
        valid = validate_gstin(inv.supplier_gstin, ctx.state_codes).valid
        if valid and inv.supplier_gstin == vendor.gstin:
            problems.append("the invoice's GSTIN is valid and is the vendor's")
    return _first(V_FACTS, problems)


def check_confidence(p: ResolverProposal, threshold: float) -> Check:
    if p.confidence < threshold:
        return _fail(V_CONFIDENCE, f"{p.confidence:.2f} is below {threshold:.2f}")
    return _ok(V_CONFIDENCE)


# --- all together -------------------------------------------------------------------


def verify(
    ctx: Context,
    inv: PurchaseInvoice,
    proposal: ResolverProposal | None,
    offered: Collection[str],
    claimed: Collection[str],
    rejected: str = "",
) -> Verification:
    """Run every check that applies to the proposal's status.

    `offered` are the rows the model was shown for this invoice; `claimed` are
    rows already matched in this batch (by the matcher or an earlier accepted
    proposal). CANNOT_DECIDE needs no checks: it goes to a person anyway.
    """
    if proposal is None:
        check = _fail(V_SCHEMA, rejected or "no valid proposal")
        return Verification(
            invoice_id=inv.invoice_id,
            passed=False,
            checks=(check,),
            final_status=InvoiceStatus.UNRESOLVED,
        )
    checks = [_ok(V_SCHEMA)]
    status = proposal.proposed_status
    if status is not ProposedStatus.CANNOT_DECIDE:
        vendor = ctx.vendor(inv)
        by_id = ctx.rows()
        rows = [by_id[r] for r in dict.fromkeys(proposal.matched_row_ids) if r in by_id]
        checks += [
            check_unknown_row(proposal, {r for r in offered if r in by_id}),
            check_row_used(proposal, claimed),
            check_evidence(ctx, inv, proposal),
            check_gstin_checksum(ctx, inv, proposal, rows),
            check_gstin_vendor(vendor, inv, proposal, rows),
        ]
        if status in ROW_STATUSES or status is ProposedStatus.NOT_IN_2B:
            checks.append(check_totals(ctx, inv, proposal, rows))
        if status in ROW_STATUSES and status is not ProposedStatus.TAX_MISMATCH:
            checks.append(check_rate(ctx, inv, rows))
        if status in ROW_STATUSES:
            checks.append(check_number(ctx, inv, rows))
        checks += [
            check_split(vendor, inv, rows),
            check_facts(ctx, inv, proposal, offered, claimed),
            check_confidence(proposal, ctx.min_confidence),
        ]
    passed = all(c.passed for c in checks)
    final = to_invoice_status(status) if passed else InvoiceStatus.UNRESOLVED
    return Verification(
        invoice_id=inv.invoice_id, passed=passed, checks=tuple(checks), final_status=final
    )
