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
