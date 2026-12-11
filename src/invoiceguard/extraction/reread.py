"""Blind re-read of low-confidence fields (PLAN_v1.md, Part B step 3).

The LLM is asked what is *printed* for one field at a time. It never sees the
other fields, the totals or what the arithmetic expects, so it can't "fix" a
genuinely wrong invoice until it adds up.

The re-read never changes a value:
- it agrees with the OCR reading: confidence goes up, with a note saying so;
- it disagrees, or can't read the field: the invoice goes to a human
  (`needs_human`), and both readings are kept in the note;
- OCR didn't find the field but the re-read did: the value is kept with low
  confidence (one reading only) and the invoice goes to a human.
So the masking rate (G2) is zero by construction; the cost is more human work.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from invoiceguard.extraction.fields import norm, parse_amount, parse_date, parse_state
from invoiceguard.extraction.schema import ExtractedInvoice, FieldValue
from invoiceguard.llm.base import LLMProvider

CONFIRMED_CONFIDENCE = 0.9
SINGLE_READING_CONFIDENCE = 0.6  # below the review threshold: a human checks it
FIELD_QUESTIONS = {
    "supplier_name": "the supplier (seller) name at the top",
    "supplier_gstin": "the supplier's GSTIN",
    "buyer_gstin": "the buyer's GSTIN (in the billed-to block)",
    "invoice_number": "the invoice number",
    "invoice_date": "the invoice date",
    "place_of_supply": "the place of supply",
    "po_number": "the purchase order (PO / order) number",
    "subtotal": "the taxable amount before tax",
    "cgst": "the CGST amount",
    "sgst": "the SGST amount",
    "igst": "the IGST amount",
    "round_off": "the round-off amount",
    "total": "the grand total",
}
AMOUNT_FIELDS = {"subtotal", "cgst", "sgst", "igst", "round_off", "total"}


@dataclass
class ReRead:
    invoice: ExtractedInvoice
    needs_human: bool = False
    asked: list[str] = field(default_factory=list)
    disagreements: dict[str, tuple[str, str]] = field(default_factory=dict)


def prompt_for(name: str) -> str:
    return (
        f"Look at this invoice image. Copy exactly what is printed as {FIELD_QUESTIONS[name]}. "
        "Do not calculate or correct anything. If it is not printed or you cannot read it, "
        'use null. Reply only with JSON: {"value": "..."}'
    )


def parse_reading(name: str, text: str, state_names: dict[str, str]) -> Any:
    if name in AMOUNT_FIELDS:
        return parse_amount(text)
    if name == "invoice_date":
        return parse_date(text)
    if name == "place_of_supply":
        return parse_state(text, state_names)
    if name.endswith("gstin"):
        return "".join(ch for ch in text.upper() if ch.isalnum()) or None
    return text.strip() or None


def same_reading(a: Any, b: Any) -> bool:
    if isinstance(a, str) and isinstance(b, str):
        return norm(a) == norm(b)
    return bool(a == b)


def reread_low_confidence(
    image: Path,
    result: ExtractedInvoice,
    provider: LLMProvider,
    threshold: float,
    state_names: dict[str, str],
) -> ReRead:
    """Re-read every header field below `threshold`; see the module docstring."""
    out = ReRead(invoice=result.model_copy(deep=True))
    for name in ExtractedInvoice.HEADER_FIELDS:
        fv: FieldValue[Any] = getattr(out.invoice, name)
        if fv.confidence >= threshold:
            continue
        out.asked.append(name)
        try:
            reply = json.loads(provider.ask(prompt_for(name), image))
            seen = reply.get("value") if isinstance(reply, dict) else None
        except (json.JSONDecodeError, OSError):
            seen = None
        second = parse_reading(name, str(seen), state_names) if seen not in (None, "") else None
        if fv.raw is None:  # OCR found no label for it
            if second is not None:
                fv.value, fv.raw, fv.confidence = second, str(seen), SINGLE_READING_CONFIDENCE
                fv.note = f"only the {provider.name} re-read found this: needs a human"
                out.needs_human = True
            continue
        if second is not None and fv.value is not None and same_reading(fv.value, second):
            fv.confidence = max(fv.confidence, CONFIRMED_CONFIDENCE)
            fv.note = "; ".join(n for n in (fv.note, f"confirmed by {provider.name} re-read") if n)
        else:
            out.needs_human = True
            out.disagreements[name] = (str(fv.value), str(second))
            fv.note = "; ".join(
                n for n in (fv.note, f"{provider.name} re-read saw {second!s}: needs a human") if n
            )
    return out
