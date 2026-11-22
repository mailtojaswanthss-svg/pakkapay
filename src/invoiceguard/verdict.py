"""Misread or real error? A blind second reading, refereed by the GST rules.

When a rule fires on fields read by OCR, there are two possible causes: the
invoice really is wrong, or OCR misread it. For each finding:

1. Look up the header fields the finding rests on (`fields_behind`).
2. Ask the LLM to read just those fields from the image again, *blind*: it is
   never told what OCR read or what the arithmetic expects, so it can't
   "fix" an invoice that is genuinely wrong (same idea as extraction/reread.py).
3. Let the rules referee:
   - both readings agree on every field  -> "real_error": two independent
     readings saw the same thing, and the rule fires on it;
   - the readings differ, and on the second reading the rule no longer
     fires -> "misread": the second reading is the self-consistent one;
   - anything else -> "unsure".

The verdict only labels a finding. It never edits the invoice, never removes a
finding and never approves anything: the reviewer still sees every finding,
now with both readings next to it. Line-item cells aren't re-read in this
version, so a finding that rests on them is never called a "real_error".
"""

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from invoiceguard.extraction.reread import FIELD_QUESTIONS, parse_reading, same_reading
from invoiceguard.extraction.schema import ExtractedInvoice, FieldValue
from invoiceguard.llm.base import LLMProvider
from invoiceguard.rules import checks
from invoiceguard.rules.types import Finding, RuleContext, RuleInvoice

log = logging.getLogger(__name__)

Label = Literal["misread", "real_error", "unsure"]

# Header fields (ExtractedInvoice names) behind each finding code.
FIELDS_BEHIND: dict[str, tuple[str, ...]] = {
    "TAX_SPLIT_WRONG": ("supplier_gstin", "place_of_supply", "cgst", "sgst", "igst"),
    "TOTAL_MISMATCH": ("subtotal", "cgst", "sgst", "igst", "round_off", "total"),
    "PLACE_OF_SUPPLY_SUSPECT": ("place_of_supply", "buyer_gstin"),
    "DATE_SUSPECT": ("invoice_date",),
    "DUPLICATE": ("supplier_gstin", "invoice_number"),
    "PO_MISMATCH": ("po_number",),
    "PAYMENT_MISMATCH": ("invoice_number", "total"),
}
# TOTAL_MISMATCH problems that compare the header with line-item cells.
LINE_PROBLEMS = {"subtotal", "tax"}
# The rule engine's short names, and RuleInvoice attribute names, for header fields.
RULE_NAMES = {"number": "invoice_number", "date": "invoice_date"}
RULE_ATTR = {"invoice_number": "number", "invoice_date": "date"}
# Checks that look at this invoice alone, so they can be re-run on the second reading.
REFEREES: dict[str, Callable[[RuleInvoice, RuleContext], list[Finding]]] = {
    "GSTIN_INVALID": checks.gstin_invalid,
    "TAX_SPLIT_WRONG": checks.tax_split_wrong,
    "TOTAL_MISMATCH": checks.total_mismatch,
    "FIELD_MISSING": checks.field_missing,
    "PLACE_OF_SUPPLY_SUSPECT": checks.place_of_supply_suspect,
    "DATE_SUSPECT": checks.date_suspect,
}


@dataclass
class Verdict:
    label: Label
    reason: str
    readings: dict[str, tuple[str, str]] = field(default_factory=dict)  # field: (OCR, second)


@dataclass
class Reading:
    """One field from the second reading: the text as read, and the parsed value."""

    text: str | None  # None: the reader says it isn't printed
    value: Any

    @property
    def unreadable(self) -> bool:
        return self.text is not None and self.value is None


def missing_names(f: Finding) -> list[str]:
    return [n.strip() for n in f.evidence.get("missing", "").split(",") if n.strip()]


def fields_behind(f: Finding) -> tuple[list[str], bool]:
    """(header fields to read again, whether line-item cells are involved too)."""
    lines = any(key == "line" or key.startswith("line ") for key in f.evidence)
    if f.code == "DUPLICATE" and "file_hash" in f.evidence:
        return [], False  # identical bytes: nothing here depends on reading the image
    if f.code == "DUPLICATE" and f.source == "matcher":
        # "Same items and total under a new number": it rests on the line items.
        return [*FIELDS_BEHIND["DUPLICATE"], "total"], True
    if f.code == "GSTIN_INVALID":
        return [f"{f.evidence.get('party', 'supplier')}_gstin"], False
    if f.code == "FIELD_MISSING":
        names = missing_names(f)
        header = [RULE_NAMES.get(n, n) for n in names if not n.startswith("line ")]
        return [n for n in header if n in FIELD_QUESTIONS], len(header) < len(names)
    if f.code == "TOTAL_MISMATCH":
        lines = lines or bool(LINE_PROBLEMS & set(f.evidence))
    return list(FIELDS_BEHIND.get(f.code, ())), lines


def blind_read(
    image: Path, names: list[str], provider: LLMProvider, state_names: dict[str, str]
) -> dict[str, Reading]:
    """Read several header fields in one request, without showing what OCR read."""
    keys = "; ".join(f'"{name}": {FIELD_QUESTIONS[name]}' for name in names)
    prompt = (
        "Look at this invoice image. For each key below, copy exactly what is printed. "
        "Do not calculate or correct anything. If a value is not printed, use null. "
        f"Keys: {keys}. Reply only with one JSON object that has exactly these keys."
    )
    reply = json.loads(provider.ask(prompt, image))
    if not isinstance(reply, dict):
        raise ValueError("the second reader did not reply with a JSON object")
    out = {}
    for name in names:
        seen = reply.get(name)
        text = None if seen in (None, "") else str(seen)
        out[name] = Reading(text, parse_reading(name, text, state_names) if text else None)
    return out


def _with_readings(ocr: ExtractedInvoice, read: dict[str, Reading]) -> ExtractedInvoice:
    second = ocr.model_copy(deep=True)
    for name, reading in read.items():
        fv: FieldValue[Any] = getattr(second, name)
        fv.value, fv.raw = reading.value, reading.text
    return second


def _text(value: Any) -> str:
    return "not printed" if value is None else str(value)


def _still_fires(f: Finding, after: list[Finding], names: list[str]) -> bool:
    same = [g for g in after if g.code == f.code and g.severity != "info"]
    if f.code == "GSTIN_INVALID":
        return any(g.evidence.get("party") == f.evidence.get("party") for g in same)
    if f.code == "FIELD_MISSING":
        still = {RULE_NAMES.get(n, n) for g in same for n in missing_names(g)}
        return bool(still & set(names))
    return bool(same)


def judge_one(
    f: Finding,
    first: RuleInvoice,
    second: RuleInvoice,
    read: dict[str, Reading],
    ctx: RuleContext,
) -> Verdict:
    if f.code == "DUPLICATE" and "file_hash" in f.evidence:
        return Verdict("real_error", "the file is byte-for-byte the same as an earlier upload")
    names, lines = fields_behind(f)
    if not names:
        why = (
            "rests on line-item cells, which are read only once" if lines else "nothing to re-read"
        )
        return Verdict("unsure", why)

    def shown(inv: RuleInvoice, name: str) -> Any:
        return getattr(inv, RULE_ATTR.get(name, name))

    readings = {n: (_text(shown(first, n)), _text(shown(second, n))) for n in names}
    if any(read[n].unreadable for n in names):
        return Verdict("unsure", "the second reading couldn't read every field", readings)
    differ = [n for n in names if not same_reading(shown(first, n), shown(second, n))]
    if not differ:
        if lines:
            return Verdict(
                "unsure",
                "both readings agree on the header, but the line items behind this "
                "finding were read only once",
                readings,
            )
        return Verdict("real_error", "two independent readings agree", readings)
    referee = REFEREES.get(f.code) if f.source == "rule" else None
    if referee is None:
        return Verdict("unsure", f"the readings differ on {', '.join(differ)}", readings)
    if _still_fires(f, referee(second, ctx), names):
        return Verdict(
            "unsure",
            f"the readings differ on {', '.join(differ)}, and the rule still fires "
            "on the second reading",
            readings,
        )
    return Verdict(
        "misread",
        f"the second reading of {', '.join(differ)} adds up: the rule no longer fires",
        readings,
    )


def judge(
    image: Path,
    ocr: ExtractedInvoice,
    first: RuleInvoice,
    findings: list[Finding],
    provider: LLMProvider,
    ctx: RuleContext,
    state_names: dict[str, str],
) -> list[Verdict | None]:
    """One verdict per finding (None for info notes), from one LLM request per invoice.

    `first` is the RuleInvoice the findings were raised on (built from `ocr`).
    """
    wanted = sorted({n for f in findings if f.severity != "info" for n in fields_behind(f)[0]})
    try:
        read = blind_read(image, wanted, provider, state_names) if wanted else {}
    except Exception as exc:  # the second reader is optional: say why it's missing
        log.warning("second reading failed for %s: %s", image.name, type(exc).__name__)
        reason = f"second reading unavailable ({type(exc).__name__})"
        return [None if f.severity == "info" else Verdict("unsure", reason) for f in findings]
    second = RuleInvoice.from_extracted(first.id, _with_readings(ocr, read)).model_copy(
        update={"file_hash": first.file_hash}
    )
    return [
        None if f.severity == "info" else judge_one(f, first, second, read, ctx) for f in findings
    ]
