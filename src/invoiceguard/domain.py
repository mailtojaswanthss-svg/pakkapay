"""Records shared by every v2 module (PLAN.md, Part 4.1).

Money is always an `int` number of paise (1 rupee = 100 paise), never a float.
In floating point 0.1 + 0.2 != 0.3, and a payables system has to add up exactly.
Percentages are `Decimal`, and every rounding is explicit (half up, to the paisa).
"""

import re
from collections.abc import Collection
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

PAISE_PER_RUPEE = 100

Paise = int  # documented alias: an amount in paise


def rupees(amount: int | str | Decimal) -> Paise:
    """Convert rupees (e.g. "1250.50") to paise, rounding half up."""
    paise = Decimal(str(amount)) * PAISE_PER_RUPEE
    return int(paise.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def percent_of(amount: Paise, rate_pct: Decimal) -> Paise:
    """`rate_pct` percent of `amount`, rounded half up to the paisa."""
    return int((Decimal(amount) * rate_pct / 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def tax_split(taxable: Paise, rate_pct: Decimal, intra_state: bool) -> tuple[Paise, Paise, Paise]:
    """(CGST, SGST, IGST) on `taxable`.

    Within one state, the rate is split equally into CGST and SGST, each rounded
    on its own (as invoices print them). Between states, the full rate is IGST.
    """
    if intra_state:
        half = percent_of(taxable, rate_pct / 2)
        return half, half, 0
    return 0, 0, percent_of(taxable, rate_pct)


def format_rupees(amount: Paise) -> str:
    """Display form, e.g. 123456 -> '₹1,234.56'."""
    sign = "-" if amount < 0 else ""
    return f"{sign}₹{Decimal(abs(amount)) / PAISE_PER_RUPEE:,.2f}"


_DIGIT_RUN = re.compile(r"\d+")


def normalise_invoice_number(number: str) -> str:
    """Upper-case letters and digits only, leading zeros dropped from each digit run.

    'inv/0042' and 'INV-042' both become 'INV42'; 'GT/26-27/007' becomes 'GT26277'.
    Zeros are dropped before separators go, so '27/007' stays two runs, not '27007'.
    This is the matcher's key, and the generator uses the same function to decide
    which typos count as easy.
    """
    unpadded = _DIGIT_RUN.sub(lambda m: m.group().lstrip("0") or "0", number.upper())
    return re.sub(r"[^0-9A-Z]", "", unpadded)


class InvoiceStatus(StrEnum):
    """What is true about an invoice's GST position. Labels never use UNRESOLVED."""

    MATCHED = "MATCHED"
    NOT_IN_2B = "NOT_IN_2B"
    SUPPLIER_3B_NOT_FILED = "SUPPLIER_3B_NOT_FILED"
    TAX_MISMATCH = "TAX_MISMATCH"
    DUPLICATE = "DUPLICATE"
    WRONG_GSTIN = "WRONG_GSTIN"
    CREDIT_NOTE = "CREDIT_NOTE"
    UNRESOLVED = "UNRESOLVED"  # the rules couldn't decide; goes to the resolver


class DocType(StrEnum):
    INVOICE = "INV"
    CREDIT_NOTE = "CRN"


class Action(StrEnum):
    """What may happen to an invoice's money (PLAN.md, Part 0 #5)."""

    RELEASE_FULL = "RELEASE_FULL"
    RELEASE_WITH_GST_HOLD = "RELEASE_WITH_GST_HOLD"
    BLOCK = "BLOCK"
    ESCALATE = "ESCALATE"


class Record(BaseModel):
    """Immutable, and rejects unknown fields, so a typo in a file fails loudly."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class Buyer(Record):
    name: str
    gstin: str
    state_code: str


class Vendor(Record):
    vendor_id: str
    name: str
    gstin: str
    state_code: str


class BatchInfo(Record):
    batch: int = Field(ge=1)
    return_period: str  # "YYYY-MM", the GSTR-2B period this batch is checked against
    as_of: date  # the day the payables run happens
    heldout: bool


class _Taxed(Record):
    taxable_paise: Paise = Field(ge=0)
    cgst_paise: Paise = Field(ge=0)
    sgst_paise: Paise = Field(ge=0)
    igst_paise: Paise = Field(ge=0)

    @property
    def tax_paise(self) -> Paise:
        return self.cgst_paise + self.sgst_paise + self.igst_paise


class PurchaseInvoice(_Taxed):
    """One line of the buyer's purchase register: what the books say is owed."""

    invoice_id: str
    batch: int
    vendor_id: str
    supplier_gstin: str
    invoice_number: str
    invoice_date: date
    place_of_supply: str
    hsn: str
    total_paise: Paise = Field(ge=0)

    @model_validator(mode="after")
    def _total_adds_up(self) -> Self:
        if self.total_paise != self.taxable_paise + self.tax_paise:
            raise ValueError(f"{self.invoice_id}: total is not taxable + tax")
        return self


class Gstr2bRow(_Taxed):
    """One row of the buyer's GSTR-2B: what the supplier reported to GSTN."""

    row_id: str
    batch: int
    return_period: str
    supplier_gstin: str
    doc_type: DocType
    invoice_number: str
    invoice_date: date
    original_invoice_number: str | None = None  # set on credit notes
    place_of_supply: str

    def is_note_against(self, supplier_gstin: str, numbers: Collection[str]) -> bool:
        """Is this the supplier's credit note against one of these normalised numbers?"""
        return (
            self.doc_type is DocType.CREDIT_NOTE
            and self.supplier_gstin == supplier_gstin
            and normalise_invoice_number(self.original_invoice_number or "") in numbers
        )


class SupplierFiling(Record):
    """Whether the supplier filed its returns for the period, as known on the run date."""

    batch: int
    supplier_gstin: str
    return_period: str
    gstr1_filed_on: date | None
    gstr3b_filed_on: date | None

    def gstr3b_filed_by(self, day: date) -> bool:
        return self.gstr3b_filed_on is not None and self.gstr3b_filed_on <= day


class PriorPayout(Record):
    """Money already paid against an invoice before this run (read from the payout system)."""

    payout_id: str
    batch: int
    vendor_id: str
    invoice_number: str  # as written in the payout's reference
    amount_paise: Paise = Field(gt=0)
    paid_on: date
