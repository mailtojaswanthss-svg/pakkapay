"""Rules-only detection results (PLAN_v1.md, Part G2 "Rules only", G4 targets).

Scores the week-3 rules on true fields and, optionally, on extracted fields.

Exact duplicates need history, so every invoice in the dataset is run in
arrival order (date, then id) and only the chosen split is scored. In
extracted mode, invoices outside the split stand in for "already processed"
history and use their true fields; the scored invoices use extracted fields.

For OCR engines it also measures H1 (G3): when OCR changes a number, do the
arithmetic rules notice?
"""

import datetime as dt
import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from invoiceguard.config import load_settings
from invoiceguard.domain import Invoice
from invoiceguard.evaluation.extraction import git_commit
from invoiceguard.evaluation.stats import pct_with_ci
from invoiceguard.extraction.pipeline import PDF_SUFFIXES, extract, needs_human_extraction
from invoiceguard.rules.checks import duplicate, tax_split_wrong, total_mismatch
from invoiceguard.rules.engine import default_context, run_rules
from invoiceguard.rules.types import RuleContext, RuleInvoice

TRUE_FIELDS = "true"
OCR_ENGINES = {"paddle", "tesseract"}
H1_TARGET = 70.0  # percent (G3)
# H1 uses image invoices with none of these injected, so a flag can only come from OCR.
ARITHMETIC_ERRORS = {"TOTAL_MISMATCH", "TAX_SPLIT_WRONG", "TAX_RATE_MISMATCH"}
AMOUNT_FIELDS = ("subtotal", "cgst", "sgst", "igst", "round_off", "total")
LINE_NUMBERS = ("quantity", "unit_price", "tax_rate", "amount")
# Week-3 rule codes, and the variants that need week-4 data (PO, bank, history).
WEEK3_CODES = (
    "GSTIN_INVALID",
    "TAX_SPLIT_WRONG",
    "TAX_RATE_MISMATCH",
    "TOTAL_MISMATCH",
    "FIELD_MISSING",
    "PLACE_OF_SUPPLY_SUSPECT",
    "DATE_SUSPECT",
    "DUPLICATE",
)
NEEDS_MATCHING = {
    ("DATE_SUSPECT", "outside_po_validity"),
    ("DATE_SUSPECT", "after_payment"),
    ("DUPLICATE", "same_items_new_number"),
}


def in_week3_scope(code: str, variant: str) -> bool:
    return code in WEEK3_CODES and (code, variant) not in NEEDS_MATCHING


@dataclass
class RuleScore:
    tp: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    fn: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    fp: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    clean_ok: int = 0
    clean_n: int = 0
    soft_ok: int = 0
    soft_n: int = 0
    invoices: int = 0
    routed: int = 0  # sent to human extraction before the rules (PLAN_v1.md, Part B step 3)
    routed_with_errors: int = 0
    # H1, counted before the human-extraction gate
    h1_changed: int = 0  # OCR changed a number
    h1_flagged: int = 0  # ...and an arithmetic rule fired
    h1_caught: int = 0  # ...or the gate sent it to a human
    h1_unchanged: int = 0
    h1_false_flags: int = 0  # arithmetic rule fired although OCR changed nothing


def ocr_changed_a_number(read: RuleInvoice, true: RuleInvoice) -> bool:
    """A number was read with the wrong value, or a line-item row was lost or added.

    A field OCR could not read at all doesn't count: that is "not read", and the
    human-extraction gate handles it.
    """
    if len(read.lines) != len(true.lines):
        return True
    pairs = [(getattr(read, name), getattr(true, name)) for name in AMOUNT_FIELDS]
    pairs += [
        (getattr(r, name), getattr(t, name))
        for r, t in zip(read.lines, true.lines, strict=True)
        for name in LINE_NUMBERS
    ]
    return any(seen is not None and seen != truth for seen, truth in pairs)


def track_h1(
    read: RuleInvoice, true: RuleInvoice, routed: bool, ctx: RuleContext, score: RuleScore
) -> None:
    # Only the two side-effect-free arithmetic checks: run_rules would add the
    # invoice to the duplicate history a second time.
    flagged = any(
        f.severity == "error"
        for check in (total_mismatch, tax_split_wrong)
        for f in check(read, ctx)
    )
    if ocr_changed_a_number(read, true):
        score.h1_changed += 1
        score.h1_flagged += flagged
        score.h1_caught += flagged or routed
    else:
        score.h1_unchanged += 1
        score.h1_false_flags += flagged


def score_invoice(found: set[str], errors: list[dict[str, str]], score: RuleScore) -> None:
    labelled = {e["code"] for e in errors}
    in_scope = {e["code"] for e in errors if in_week3_scope(e["code"], e["variant"])}
    for code in in_scope:
        (score.tp if code in found else score.fn)[code] += 1
    for code in found - labelled:
        score.fp[code] += 1
    score.invoices += 1
    if not errors:
        score.clean_n += 1
        score.clean_ok += not found
    elif all(e["kind"] == "soft" for e in errors):
        score.soft_n += 1
        score.soft_ok += not found


def _as_of(data_dir: Path) -> dt.date:
    manifest = json.loads((data_dir / "manifest.json").read_text(encoding="utf-8"))
    return dt.date.fromisoformat(manifest["as_of_date"])


def _applies(engine: str, file: str) -> bool:
    if engine == TRUE_FIELDS:
        return True
    return (Path(file).suffix.lower() in PDF_SUFFIXES) == (engine == "pdf_text")


def evaluate_rules(
    data_dir: Path, split: str, engines: list[str], limit: int | None
) -> dict[str, Any]:
    commit = git_commit()  # read before the long run, so later edits don't relabel it
    invoices = [
        Invoice.model_validate(i)
        for i in json.loads((data_dir / "invoices.json").read_text(encoding="utf-8"))
    ]
    labels = {
        e["invoice_id"]: e
        for e in json.loads((data_dir / "labels.json").read_text(encoding="utf-8"))
    }
    as_of = _as_of(data_dir)
    ordered = sorted(invoices, key=lambda inv: (inv.date, inv.id))
    scores: dict[str, RuleScore] = {}
    for engine in engines:
        scored = [
            inv.id
            for inv in ordered
            if labels[inv.id]["split"] == split and _applies(engine, labels[inv.id]["file"])
        ]
        chosen = set(scored[:limit] if limit else scored)
        ctx = default_context(as_of)
        threshold = load_settings().extraction.min_field_confidence
        score = RuleScore()
        for inv in ordered:
            label = labels[inv.id]
            routed = False
            if inv.id in chosen and engine != TRUE_FIELDS:
                extracted = extract(data_dir / label["file"], engine)
                routed = bool(needs_human_extraction(extracted, threshold))
                rule_inv = RuleInvoice.from_extracted(inv.id, extracted)
                injected = {e["code"] for e in label["errors"]}
                if engine in OCR_ENGINES and not injected & ARITHMETIC_ERRORS:
                    track_h1(rule_inv, RuleInvoice.from_domain(inv), routed, ctx, score)
            else:
                rule_inv = RuleInvoice.from_domain(inv)
            if routed:
                duplicate(rule_inv, ctx)  # still enters the history: later duplicates match it
                score.routed += 1
                score.routed_with_errors += any(
                    in_week3_scope(e["code"], e["variant"]) for e in label["errors"]
                )
                continue
            findings = run_rules(rule_inv, ctx)
            if inv.id in chosen:
                found = {f.code for f in findings if f.severity != "info"}
                score_invoice(found, label["errors"], score)
        scores[engine] = score
    return {
        "commit": commit,
        "split": split,
        "data_dir": data_dir.as_posix(),
        "scores": scores,
    }


def _precision(tp: int, fp: int) -> str:
    return pct_with_ci(tp, tp + fp)


def to_markdown(report: dict[str, Any], config_note: str) -> str:
    engines = list(report["scores"])
    out = [
        f"# Rules-only results ({report['split']} split)",
        "",
        f"Commit `{report['commit']}` · data `{report['data_dir']}` · "
        "95% Wilson intervals in brackets.",
        config_note,
        "",
        "Week-3 rules only. Variants that need PO, bank or history data (week 4) are "
        "left out of recall: DATE_SUSPECT outside PO validity / after payment, and "
        "DUPLICATE with a new number. `true` = ground-truth fields; other columns = "
        "fields extracted by that engine from that engine's files.",
        "",
        "## Precision on invoices that should raise nothing",
        "",
        "OCR output that isn't confident goes to human extraction first and isn't scored "
        "here (no LLM re-read in this run, so this is the most human work it could take).",
        "",
        "| Engine | Invoices | Sent to a human first | ...of which carry an error | "
        "Checked automatically | Clean invoices with no finding (G4 ≥ 98%) | "
        "Soft-pattern invoices with no finding |",
        "|---|---|---|---|---|---|---|",
    ]
    for engine in engines:
        s = report["scores"][engine]
        total = s.invoices + s.routed
        out.append(
            f"| {engine} | {total} | {pct_with_ci(s.routed, total)} | {s.routed_with_errors} | "
            f"{s.invoices} | {pct_with_ci(s.clean_ok, s.clean_n)} | "
            f"{pct_with_ci(s.soft_ok, s.soft_n)} |"
        )
    out += [
        "",
        "## Recall and precision per error type (G4: recall ≥ 95% on true fields)",
        "",
        "| Code | " + " | ".join(f"{e} recall | {e} precision" for e in engines) + " |",
        "|---|" + "---|---|" * len(engines),
    ]
    for code in WEEK3_CODES:
        cells = []
        for engine in engines:
            s = report["scores"][engine]
            tp, fn, fp = s.tp[code], s.fn[code], s.fp[code]
            cells += [pct_with_ci(tp, tp + fn), _precision(tp, fp)]
        out.append(f"| {code} | " + " | ".join(cells) + " |")
    out.append("")
    ocr = [e for e in engines if e in OCR_ENGINES]
    if ocr:
        out += h1_markdown(report, ocr)
    return "\n".join(out)


def h1_markdown(report: dict[str, Any], engines: list[str]) -> list[str]:
    out = [
        "## H1: do the arithmetic rules notice when OCR changes a number?",
        "",
        "Image invoices with no injected TOTAL_MISMATCH, TAX_SPLIT_WRONG or TAX_RATE_MISMATCH, "
        "so a flag can only come from OCR. *Changed a number* = a header amount or line-item "
        "number read with the wrong value, or a line-item row lost or added (fields not read "
        "at all don't count). *Flagged* = TOTAL_MISMATCH or TAX_SPLIT_WRONG on the extracted "
        "fields, counted before the human-extraction gate.",
        "",
        f"| Engine | OCR changed a number | Flagged by arithmetic (H1 ≥ {H1_TARGET:.0f}%) | "
        "Caught by the gate or arithmetic | OCR changed nothing | Flagged anyway |",
        "|---|---|---|---|---|---|",
    ]
    for engine in engines:
        s = report["scores"][engine]
        out.append(
            f"| {engine} | {s.h1_changed} | {pct_with_ci(s.h1_flagged, s.h1_changed)} | "
            f"{pct_with_ci(s.h1_caught, s.h1_changed)} | {s.h1_unchanged} | "
            f"{pct_with_ci(s.h1_false_flags, s.h1_unchanged)} |"
        )
    if report["split"] == "test" and "paddle" in engines:
        s = report["scores"]["paddle"]
        rate = 100 * s.h1_flagged / s.h1_changed if s.h1_changed else 0.0
        verdict = "**pass**" if rate >= H1_TARGET else "**fail**"
        out += ["", f"**H1 (paddle, the chosen engine):** {rate:.1f}% → {verdict}"]
    out.append("")
    return out
