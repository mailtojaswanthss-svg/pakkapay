"""extract(file) → ExtractedInvoice. Text PDFs use pdfplumber; images use an OCR engine."""

import time
from pathlib import Path

from invoiceguard.config import load_state_names
from invoiceguard.extraction.engines import ENGINES
from invoiceguard.extraction.fields import map_fields
from invoiceguard.extraction.schema import ExtractedInvoice

PDF_SUFFIXES = {".pdf"}
DEFAULT_IMAGE_ENGINE = "paddle"


def default_engine(path: Path) -> str:
    return "pdf_text" if path.suffix.lower() in PDF_SUFFIXES else DEFAULT_IMAGE_ENGINE


def extract(path: Path, engine: str | None = None) -> ExtractedInvoice:
    engine = engine or default_engine(path)
    if engine not in ENGINES:
        raise ValueError(f"unknown engine {engine!r}; choose from {sorted(ENGINES)}")
    if engine == "pdf_text" and path.suffix.lower() not in PDF_SUFFIXES:
        raise ValueError(f"pdf_text needs a PDF, got {path.name}")
    start = time.perf_counter()
    page = ENGINES[engine](path)
    result = map_fields(
        page.words, page.segments, engine, load_state_names(), from_ocr=engine != "pdf_text"
    )
    result.seconds = time.perf_counter() - start
    return result


# Fields every B2B tax invoice prints (Rule 46). On an OCR'd image, "not found"
# usually means "not read", so the rules mustn't call it missing.
REQUIRED_ON_IMAGES = (
    "supplier_gstin",
    "buyer_gstin",
    "invoice_number",
    "invoice_date",
    "place_of_supply",
    "subtotal",
    "total",
)


def needs_human_extraction(result: ExtractedInvoice, threshold: float) -> list[str]:
    """Why this extraction can't go straight to the rules (PLAN_v1.md, Part B step 3).

    Empty for text PDFs read exactly. For OCR output: fields below `threshold`,
    required fields not found, a table with no rows, or a line cell not read.
    """
    if result.engine == "pdf_text":
        return []
    reasons = [f"low confidence: {name}" for name in result.low_confidence_fields(threshold)]
    reasons += [
        f"not read: {name}" for name in REQUIRED_ON_IMAGES if getattr(result, name).value is None
    ]
    if not result.lines:
        reasons.append("no line items read")
    for i, line in enumerate(result.lines, start=1):
        weak = [
            name
            for name in ("hsn_sac", "quantity", "unit_price", "tax_rate", "amount")
            if getattr(line, name).value is None or getattr(line, name).confidence < threshold
        ]
        if weak:
            reasons.append(f"line {i}: {', '.join(weak)}")
    return reasons
