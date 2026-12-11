"""Inputs and outputs of the rules engine (PLAN_v1.md, Part E3).

Rules see one `RuleInvoice`, built from either the ground truth
(`domain.Invoice`) or an extraction (`ExtractedInvoice`), so the same rules run
on true fields and on extracted fields.

A field the extractor found a label for but couldn't read is listed in
`unreadable`: rules skip it, and FIELD_MISSING doesn't fire for it, because
the invoice may well print it (that case goes to human extraction instead).
"""

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from invoiceguard.config import RateTable
from invoiceguard.domain import Invoice
from invoiceguard.extraction.schema import ExtractedInvoice, FieldValue
from invoiceguard.settings import RulesSettings

Severity = Literal["error", "warn", "info"]
ZERO = Decimal(0)


class RuleLine(BaseModel):
    description: str | None
    hsn_sac: str | None
    quantity: Decimal | None
    unit_price: Decimal | None
    tax_rate: Decimal | None
    amount: Decimal | None


class RuleInvoice(BaseModel):
    id: str
    number: str | None
    date: dt.date | None
    supplier_gstin: str | None
    supplier_state: str | None
    buyer_gstin: str | None
    buyer_state: str | None
    place_of_supply: str | None
    po_number: str | None
    lines: list[RuleLine]
    subtotal: Decimal | None
    cgst: Decimal | None
    sgst: Decimal | None
    igst: Decimal | None
    round_off: Decimal | None
    total: Decimal | None
    file_hash: str | None = None
    unreadable: frozenset[str] = frozenset()

    @classmethod
    def from_domain(cls, inv: Invoice) -> "RuleInvoice":
        return cls(
            id=inv.id,
            number=inv.number,
            date=inv.date,
            supplier_gstin=inv.supplier.gstin,
            supplier_state=inv.supplier.state_code,
            buyer_gstin=inv.buyer.gstin,
            buyer_state=inv.buyer.state_code,
            place_of_supply=inv.place_of_supply,
            po_number=inv.po_number,
            lines=[RuleLine(**line.model_dump(exclude={"unit"})) for line in inv.lines],
            subtotal=inv.subtotal,
            cgst=inv.cgst,
            sgst=inv.sgst,
            igst=inv.igst,
            round_off=inv.round_off,
            total=inv.total,
        )

    @classmethod
    def from_extracted(cls, inv_id: str, ext: ExtractedInvoice) -> "RuleInvoice":
        unreadable: set[str] = set()

        def value[T](name: str, fv: FieldValue[T]) -> T | None:
            if fv.value is None and fv.raw is not None:
                unreadable.add(name)
            return fv.value

        def tax(name: str, fv: FieldValue[Decimal]) -> Decimal | None:
            # Invoices leave out tax lines that are zero, so "not printed" means 0.
            return ZERO if fv.raw is None else value(name, fv)

        supplier_gstin = value("supplier_gstin", ext.supplier_gstin)
        buyer_gstin = value("buyer_gstin", ext.buyer_gstin)
        lines = []
        for i, line in enumerate(ext.lines):
            lines.append(
                RuleLine(
                    description=line.description.value,
                    hsn_sac=value(f"lines.{i}.hsn_sac", line.hsn_sac),
                    quantity=value(f"lines.{i}.quantity", line.quantity),
                    unit_price=value(f"lines.{i}.unit_price", line.unit_price),
                    tax_rate=value(f"lines.{i}.tax_rate", line.tax_rate),
                    amount=value(f"lines.{i}.amount", line.amount),
                )
            )
        return cls(
            id=inv_id,
            number=value("number", ext.invoice_number),
            date=value("date", ext.invoice_date),
            supplier_gstin=supplier_gstin,
            supplier_state=state_from_gstin(supplier_gstin),
            buyer_gstin=buyer_gstin,
            buyer_state=state_from_gstin(buyer_gstin),
            place_of_supply=value("place_of_supply", ext.place_of_supply),
            po_number=value("po_number", ext.po_number),
            lines=lines,
            subtotal=value("subtotal", ext.subtotal),
            cgst=tax("cgst", ext.cgst),
            sgst=tax("sgst", ext.sgst),
            igst=tax("igst", ext.igst),
            round_off=tax("round_off", ext.round_off),
            total=value("total", ext.total),
            unreadable=frozenset(unreadable),
        )


def state_from_gstin(gstin: str | None) -> str | None:
    """The state code is the GSTIN's first two digits (if they are digits)."""
    if gstin and len(gstin) >= 2 and gstin[:2].isdigit():
        return gstin[:2]
    return None


class Finding(BaseModel):
    code: str
    severity: Severity
    message: str
    evidence: dict[str, str] = {}
    source: Literal["rule", "matcher", "model"] = "rule"


@dataclass
class RuleContext:
    """Everything a rule needs besides the invoice itself."""

    rates: RateTable
    settings: RulesSettings
    state_codes: frozenset[str]
    as_of_date: dt.date
    b2c: bool = False  # private e-commerce set: no buyer GSTIN expected
    # (supplier GSTIN, invoice number, financial year) of invoices already seen
    seen_numbers: dict[tuple[str, str, int], str] = field(default_factory=dict)
    seen_hashes: dict[str, str] = field(default_factory=dict)
