"""Procedural invoice layouts: random but repeatable combinations of style choices.

Real suppliers each use their own template, so every supplier gets one layout.
Some layouts are kept for test suppliers only (held out), to measure how
extraction copes with designs it has never seen.
"""

import random

from pydantic import BaseModel

BASE_STYLES = ("classic", "modern", "dense", "minimal")
FONTS = ("Helvetica", "Times-Roman", "Courier")
COLUMN_ORDERS = (
    ("sno", "desc", "hsn", "qty", "unit", "rate", "taxrate", "amount"),
    ("desc", "hsn", "qty", "rate", "taxrate", "amount"),
    ("sno", "hsn", "desc", "qty", "rate", "amount", "taxrate"),
    ("desc", "qty", "unit", "rate", "hsn", "taxrate", "amount"),
)
LABELS: dict[str, tuple[str, ...]] = {
    "title": ("TAX INVOICE", "Tax Invoice", "GST INVOICE", "INVOICE"),
    "number": ("Invoice No.", "Invoice No:", "Bill No.", "Inv #", "Invoice Number"),
    "date": ("Date", "Invoice Date", "Dated", "Inv. Date"),
    "gstin": ("GSTIN", "GSTIN/UIN", "GST No."),
    "place": ("Place of Supply", "Place of supply", "POS"),
    "po": ("PO No.", "Your Order No.", "PO Ref", "Buyer's Order No."),
    "buyer": ("Bill To", "Buyer", "Billed To", "Customer"),
    "subtotal": ("Taxable Value", "Sub Total", "Taxable Amount", "Total before tax"),
    "total": ("Grand Total", "Total", "Invoice Total", "Amount Payable"),
    "round_off": ("Round Off", "Rounding", "R/O"),
}
DATE_FORMATS = ("%d-%m-%Y", "%d/%m/%Y", "%d %b %Y", "%d.%m.%Y")
CURRENCY_PREFIXES = ("", "Rs. ", "INR ")


class LayoutSpec(BaseModel):
    id: str
    base: str
    font: str
    font_size: int
    header_align: str
    columns: tuple[str, ...]
    labels: dict[str, str]
    date_format: str
    indian_grouping: bool
    currency: str
    border: str  # grid | lines | none
    totals_side: str  # right | left
    buyer_side: str  # left | right
    place_style: str  # name_code | name | code
    heldout: bool = False


def _random_spec(rng: random.Random, layout_id: str) -> LayoutSpec:
    return LayoutSpec(
        id=layout_id,
        base=rng.choice(BASE_STYLES),
        font=rng.choice(FONTS),
        font_size=rng.choice((8, 9, 10)),
        header_align=rng.choice(("left", "center", "right")),
        columns=rng.choice(COLUMN_ORDERS),
        labels={key: rng.choice(options) for key, options in LABELS.items()},
        date_format=rng.choice(DATE_FORMATS),
        indian_grouping=rng.random() < 0.7,
        currency=rng.choice(CURRENCY_PREFIXES),
        border=rng.choice(("grid", "lines", "none")),
        totals_side=rng.choice(("right", "right", "left")),
        buyer_side=rng.choice(("left", "right")),
        place_style=rng.choice(("name_code", "name", "code")),
    )


def make_layout_specs(rng: random.Random, n: int, n_heldout: int) -> list[LayoutSpec]:
    """Return n distinct layouts; the last n_heldout are marked held out."""
    specs: list[LayoutSpec] = []
    seen: set[str] = set()
    while len(specs) < n:
        spec = _random_spec(rng, f"L{len(specs):02d}")
        fingerprint = spec.model_dump_json(exclude={"id"})
        if fingerprint not in seen:
            seen.add(fingerprint)
            specs.append(spec)
    for spec in specs[n - n_heldout :]:
        spec.heldout = True
    return specs
