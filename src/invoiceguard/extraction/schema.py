"""Data types for extraction.

Every engine (pdfplumber, PaddleOCR, Tesseract) produces `Segment`s: short
runs of text with a position on the page and a confidence. The field mapper
only sees segments, so engines are interchangeable and comparable.

Coordinates are fractions of the page (0-1), so PDF points and image pixels mix.
"""

import datetime as dt
from decimal import Decimal
from typing import ClassVar

from pydantic import BaseModel, Field


class Segment(BaseModel):
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    conf: float = Field(ge=0, le=1)

    @property
    def xc(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def yc(self) -> float:
        return (self.y0 + self.y1) / 2


def merge_segments(parts: list[Segment]) -> Segment:
    """One segment covering `parts` (text joined with spaces, lowest confidence)."""
    return Segment(
        text=" ".join(p.text for p in parts),
        x0=min(p.x0 for p in parts),
        y0=min(p.y0 for p in parts),
        x1=max(p.x1 for p in parts),
        y1=max(p.y1 for p in parts),
        conf=min(p.conf for p in parts),
    )


class FieldValue[T](BaseModel):
    value: T | None = None
    confidence: float = 0.0  # 0 when the field wasn't found
    raw: str | None = None  # text the value was parsed from
    note: str | None = None  # e.g. "gstin repaired: 0->O at position 6"


class ExtractedLine(BaseModel):
    description: FieldValue[str] = FieldValue[str]()
    hsn_sac: FieldValue[str] = FieldValue[str]()
    quantity: FieldValue[Decimal] = FieldValue[Decimal]()
    unit_price: FieldValue[Decimal] = FieldValue[Decimal]()
    tax_rate: FieldValue[Decimal] = FieldValue[Decimal]()
    amount: FieldValue[Decimal] = FieldValue[Decimal]()


class ExtractedInvoice(BaseModel):
    engine: str
    supplier_name: FieldValue[str] = FieldValue[str]()
    supplier_gstin: FieldValue[str] = FieldValue[str]()
    buyer_gstin: FieldValue[str] = FieldValue[str]()
    invoice_number: FieldValue[str] = FieldValue[str]()
    invoice_date: FieldValue[dt.date] = FieldValue[dt.date]()
    place_of_supply: FieldValue[str] = FieldValue[str]()  # state code
    po_number: FieldValue[str] = FieldValue[str]()
    subtotal: FieldValue[Decimal] = FieldValue[Decimal]()
    cgst: FieldValue[Decimal] = FieldValue[Decimal]()
    sgst: FieldValue[Decimal] = FieldValue[Decimal]()
    igst: FieldValue[Decimal] = FieldValue[Decimal]()
    round_off: FieldValue[Decimal] = FieldValue[Decimal]()
    total: FieldValue[Decimal] = FieldValue[Decimal]()
    lines: list[ExtractedLine] = []
    seconds: float = 0.0

    HEADER_FIELDS: ClassVar[tuple[str, ...]] = (
        "supplier_name",
        "supplier_gstin",
        "buyer_gstin",
        "invoice_number",
        "invoice_date",
        "place_of_supply",
        "po_number",
        "subtotal",
        "cgst",
        "sgst",
        "igst",
        "round_off",
        "total",
    )

    def low_confidence_fields(self, threshold: float) -> list[str]:
        return [
            name
            for name in self.HEADER_FIELDS
            if getattr(self, name).value is not None and getattr(self, name).confidence < threshold
        ]
