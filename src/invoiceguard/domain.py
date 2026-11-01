"""Core data types shared by the generator, extraction and rules.

Amounts are Decimal rupees. Optional fields are None when missing from the
invoice, which is how FIELD_MISSING errors show up.
"""

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel

PAISE = Decimal("0.01")
RUPEE = Decimal("1")


def money(value: Decimal | int | str) -> Decimal:
    """Round to paise, half up (how invoices round)."""
    return Decimal(value).quantize(PAISE, rounding=ROUND_HALF_UP)


class Party(BaseModel):
    name: str
    gstin: str | None
    state_code: str
    address: str


class Supplier(BaseModel):
    id: str
    party: Party
    category: str
    items: list[str]  # HSN/SAC codes this supplier sells
    base_prices: dict[str, Decimal]  # HSN/SAC → usual unit price
    invoice_prefix: str
    number_style: int
    layout_id: str


class LineItem(BaseModel):
    description: str
    hsn_sac: str | None
    quantity: Decimal
    unit: str
    unit_price: Decimal
    tax_rate: Decimal  # percent, e.g. 18
    amount: Decimal  # taxable value of the line


class Invoice(BaseModel):
    id: str
    number: str
    date: dt.date
    supplier_id: str
    supplier: Party
    buyer: Party
    place_of_supply: str | None  # state code
    po_number: str | None
    lines: list[LineItem]
    subtotal: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    round_off: Decimal
    total: Decimal


class POLine(BaseModel):
    description: str
    hsn_sac: str
    quantity: Decimal
    unit: str
    unit_price: Decimal


class PurchaseOrder(BaseModel):
    id: str
    number: str
    supplier_id: str
    buyer_gstin: str
    date: dt.date
    valid_until: dt.date
    lines: list[POLine]
    total: Decimal  # taxable value, before GST


class BankTxn(BaseModel):
    id: str
    date: dt.date
    amount: Decimal
    reference: str
    counterparty: str
