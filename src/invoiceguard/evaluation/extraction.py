"""Extraction accuracy against ground truth (PLAN.md, Part G1 and G4).

Scores each engine on the invoices it applies to (pdf_text on PDFs, OCR engines
on images), split by file type / noise level and seen vs held-out layouts.
"""

import json
import subprocess
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from invoiceguard.config import PROJECT_ROOT
from invoiceguard.domain import Invoice
from invoiceguard.evaluation.stats import pct_with_ci, percentile
from invoiceguard.extraction.fields import norm
from invoiceguard.extraction.pipeline import PDF_SUFFIXES, extract
from invoiceguard.extraction.schema import ExtractedInvoice

ZERO_WHEN_ABSENT = {"cgst", "sgst", "igst", "round_off"}  # invoices omit zero tax lines
LINE_CELLS = ("description", "hsn_sac", "quantity", "unit_price", "tax_rate", "amount")


def truth_fields(inv: Invoice) -> dict[str, Any]:
    return {
        "supplier_name": inv.supplier.name,
        "supplier_gstin": inv.supplier.gstin,
        "buyer_gstin": inv.buyer.gstin,
        "invoice_number": inv.number,
        "invoice_date": inv.date,
        "place_of_supply": inv.place_of_supply,
        "po_number": inv.po_number,
        "subtotal": inv.subtotal,
        "cgst": inv.cgst,
        "sgst": inv.sgst,
        "igst": inv.igst,
        "round_off": inv.round_off,
        "total": inv.total,
    }


def same(field_name: str, got: Any, want: Any) -> bool:
    if field_name in ZERO_WHEN_ABSENT:
        got = Decimal(0) if got is None else got
        want = Decimal(0) if want is None else want
    if got is None or want is None:
        return got is None and want is None
    if isinstance(want, Decimal):
        return isinstance(got, Decimal) and got == want
    if isinstance(want, str):
        return norm(str(got)) == norm(want)
    return bool(got == want)


@dataclass
class Score:
    fields_ok: int = 0
    fields_n: int = 0
    cells_ok: int = 0
    cells_n: int = 0
    invoices: int = 0
    perfect: int = 0
    seconds: list[float] = field(default_factory=list)
    per_field: dict[str, list[int]] = field(default_factory=lambda: defaultdict(lambda: [0, 0]))


def score_one(result: ExtractedInvoice, truth: Invoice, score: Score) -> None:
    all_ok = True
    for name, want in truth_fields(truth).items():
        ok = same(name, getattr(result, name).value, want)
        score.fields_ok += ok
        score.fields_n += 1
        score.per_field[name][0] += ok
        score.per_field[name][1] += 1
        all_ok &= ok
    for i, line in enumerate(truth.lines):
        got = result.lines[i] if i < len(result.lines) else None
        for cell in LINE_CELLS:
            ok = got is not None and same(cell, getattr(got, cell).value, getattr(line, cell))
            score.cells_ok += ok
            score.cells_n += 1
            all_ok &= ok
    all_ok &= len(result.lines) == len(truth.lines)
    score.invoices += 1
    score.perfect += all_ok
    score.seconds.append(result.seconds)


def git_commit() -> str:
    out = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    dirty = subprocess.run(
        ["git", "status", "--porcelain", "--", "src", "config"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    return out.stdout.strip() + ("-dirty" if dirty else "")


def evaluate(data_dir: Path, split: str, engines: list[str], limit: int | None) -> dict[str, Any]:
    invoices = {
        i["id"]: Invoice.model_validate(i)
        for i in json.loads((data_dir / "invoices.json").read_text(encoding="utf-8"))
    }
    labels = [
        entry
        for entry in json.loads((data_dir / "labels.json").read_text(encoding="utf-8"))
        if entry["split"] == split
    ]
    scores: dict[tuple[str, str, str], Score] = defaultdict(Score)
    for engine in engines:
        wants_pdf = engine == "pdf_text"
        chosen = [
            entry
            for entry in labels
            if (Path(entry["file"]).suffix.lower() in PDF_SUFFIXES) == wants_pdf
        ]
        chosen = chosen[:limit] if limit else chosen
        if chosen:  # warm-up so model loading isn't counted as per-page time
            extract(data_dir / chosen[0]["file"], engine)
        for entry in chosen:
            result = extract(data_dir / entry["file"], engine)
            kind = "pdf" if wants_pdf else f"image-{entry['noise']}"
            layout = "unseen layout" if entry["layout_heldout"] else "seen layout"
            score_one(result, invoices[entry["invoice_id"]], scores[(engine, kind, layout)])
    return {"commit": git_commit(), "split": split, "data_dir": str(data_dir), "scores": scores}


def to_markdown(report: dict[str, Any]) -> str:
    rows = [
        "| Engine | Files | Layouts | Invoices | Header fields | Line-item cells | "
        "All correct | p50 s | p95 s |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    per_engine: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for (engine, kind, layout), s in sorted(report["scores"].items()):
        rows.append(
            f"| {engine} | {kind} | {layout} | {s.invoices} | "
            f"{pct_with_ci(s.fields_ok, s.fields_n)} | "
            f"{pct_with_ci(s.cells_ok, s.cells_n)} | {pct_with_ci(s.perfect, s.invoices)} | "
            f"{percentile(s.seconds, 0.5):.2f} | {percentile(s.seconds, 0.95):.2f} |"
        )
        for name, (ok, n) in s.per_field.items():
            per_engine[engine][name][0] += ok
            per_engine[engine][name][1] += n
    engines = sorted(per_engine)
    field_rows = ["| Field | " + " | ".join(engines) + " |", "|---|" + "---|" * len(engines)]
    for name in ExtractedInvoice.HEADER_FIELDS:
        field_rows.append(
            f"| {name} | " + " | ".join(pct_with_ci(*per_engine[e][name]) for e in engines) + " |"
        )
    return "\n".join(
        [
            f"# Extraction results ({report['split']} split)",
            "",
            f"Commit `{report['commit']}` · data `{report['data_dir']}` · "
            "95% Wilson intervals in brackets.",
            "Development numbers on the validation split; "
            "test-split numbers are reported once per milestone.",
            "",
            "## By engine, file type and layout",
            "",
            *rows,
            "",
            "## Per header field",
            "",
            *field_rows,
            "",
        ]
    )
