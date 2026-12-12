"""What the matcher reports for each invoice (PLAN.md, Part 4.3)."""

from collections import Counter
from enum import StrEnum

from pydantic import Field

from invoiceguard.domain import InvoiceStatus, Paise, Record


class Reason(StrEnum):
    """Why the matcher reached its status. Every result carries at least one."""

    EXACT = "EXACT"  # number, date and amounts agree exactly
    NUMBER_NORMALISED = "NUMBER_NORMALISED"  # equal only after ignoring case, punctuation, zeros
    WITHIN_TOLERANCE = "WITHIN_TOLERANCE"  # an amount or date gap small enough to be rounding
    DUPLICATE_IN_BOOKS = "DUPLICATE_IN_BOOKS"  # the same vendor and number booked earlier
    ALREADY_PAID = "ALREADY_PAID"  # prior payouts already cover the whole invoice
    GSTIN_CHECKSUM_FAILS = "GSTIN_CHECKSUM_FAILS"
    GSTIN_NOT_VENDORS = "GSTIN_NOT_VENDORS"  # valid, but not the GSTIN in the vendor master
    NO_ROW_FOR_SUPPLIER = "NO_ROW_FOR_SUPPLIER"  # nothing unclaimed in 2B from this supplier
    NUMBER_NOT_FOUND = "NUMBER_NOT_FOUND"  # supplier has unclaimed rows, none with this number
    TAX_SHORT_IN_2B = "TAX_SHORT_IN_2B"
    TAX_HIGHER_IN_2B = "TAX_HIGHER_IN_2B"
    TAXABLE_DIFFERS = "TAXABLE_DIFFERS"
    DATE_DIFFERS = "DATE_DIFFERS"
    TAX_HEADS_WRONG = "TAX_HEADS_WRONG"  # IGST vs CGST+SGST doesn't fit the states
    CREDIT_NOTE_AGAINST = "CREDIT_NOTE_AGAINST"
    GSTR3B_NOT_FILED = "GSTR3B_NOT_FILED"  # by the run date


class Candidate(Record):
    """A 2B row that might belong to an unresolved invoice, with why it was picked."""

    row_id: str
    same_amounts: bool  # taxable and tax within tolerance
    date_gap_days: int = Field(ge=0)
    number_similarity: float = Field(ge=0, le=1)  # of the normalised numbers, 1 = equal


class MatchResult(Record):
    invoice_id: str
    status: InvoiceStatus
    reasons: tuple[Reason, ...] = Field(min_length=1)
    row_ids: tuple[str, ...] = ()  # the 2B rows this invoice claims (invoice row, credit notes)
    related: str | None = None  # the earlier invoice id, or the prior payout ids, for duplicates
    taxable_gap_paise: Paise = 0  # 2B minus books, when a row was found
    tax_gap_paise: Paise = 0
    candidates: tuple[Candidate, ...] = ()  # only for UNRESOLVED


class BatchMatch(Record):
    batch: int
    results: tuple[MatchResult, ...]
    unclaimed_row_ids: tuple[str, ...]  # 2B rows no invoice claimed (exceptions, or the resolver's)

    def by_status(self) -> Counter[InvoiceStatus]:
        return Counter(r.status for r in self.results)

    def result_for(self, invoice_id: str) -> MatchResult:
        return next(r for r in self.results if r.invoice_id == invoice_id)
