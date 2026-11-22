"""How often is the misread-vs-real-error verdict right?

For the image invoices of a split: extract with OCR, run the single-invoice
rules on the extracted fields, and ask for a verdict on every finding (one LLM
request per invoice). The truth comes from the labels: a finding whose code
was injected into that invoice is a real error. Any other finding was caused
by extraction, because on true fields the rules raise nothing they shouldn't
(rules_val.md), so it is a misread.

Counted before the human-extraction gate, so there are enough findings to
measure; the findings on invoices that would have passed the gate are
reported separately.
"""

import statistics
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from invoiceguard.analysis import dataset_as_of
from invoiceguard.config import load_settings, load_state_names
from invoiceguard.evaluation.extraction import git_commit
from invoiceguard.evaluation.matching import load_labels
from invoiceguard.evaluation.stats import pct_with_ci
from invoiceguard.extraction.pipeline import PDF_SUFFIXES, extract, needs_human_extraction
from invoiceguard.llm.base import provider_for
from invoiceguard.rules.checks import WEEK3_CHECKS, duplicate
from invoiceguard.rules.engine import default_context
from invoiceguard.rules.types import RuleInvoice
from invoiceguard.verdict import judge

# The duplicate check needs every earlier invoice; the rest look at one invoice.
SINGLE_INVOICE_CHECKS = tuple(c for c in WEEK3_CHECKS if c is not duplicate)
LABELS = ("misread", "real_error", "unsure")
TRUTHS = ("misread", "real_error")


@dataclass
class Row:
    invoice_id: str
    code: str
    truth: str  # misread | real_error
    label: str  # misread | real_error | unsure
    gated: bool  # the invoice would have gone to human extraction anyway


def evaluate_verdict(data_dir: Path, split: str, engine: str, limit: int | None) -> dict[str, Any]:
    commit = git_commit()  # read before the long run, so later edits don't relabel it
    labels = load_labels(data_dir)
    ctx = default_context(dataset_as_of(data_dir))
    threshold = load_settings().extraction.min_field_confidence
    states = load_state_names()
    images = sorted(
        (e for e in labels.values() if e["split"] == split),
        key=lambda e: e["invoice_id"],
    )
    images = [e for e in images if Path(e["file"]).suffix.lower() not in PDF_SUFFIXES]
    images = images[:limit] if limit else images
    rows: list[Row] = []
    seconds: list[float] = []
    model = ""
    for entry in images:
        path = data_dir / entry["file"]
        read = extract(path, engine)
        first = RuleInvoice.from_extracted(entry["invoice_id"], read)
        findings = [
            f for check in SINGLE_INVOICE_CHECKS for f in check(first, ctx) if f.severity != "info"
        ]
        if not findings:
            continue
        provider = provider_for(path)
        model = str(getattr(provider, "model", provider.name))
        start = time.perf_counter()
        verdicts = judge(path, read, first, findings, provider, ctx, states)
        seconds.append(time.perf_counter() - start)
        gated = bool(needs_human_extraction(read, threshold))
        injected = {e["code"] for e in entry["errors"]}
        for f, v in zip(findings, verdicts, strict=True):
            truth = "real_error" if f.code in injected else "misread"
            rows.append(Row(entry["invoice_id"], f.code, truth, v.label if v else "unsure", gated))
    return {
        "commit": commit,
        "split": split,
        "engine": engine,
        "data_dir": data_dir.as_posix(),
        "model": model,
        "images": len(images),
        "with_findings": len(seconds),
        "median_seconds": statistics.median(seconds) if seconds else 0.0,
        "rows": rows,
    }


def _rate(rows: list[Row], truth: str, label: str) -> str:
    pool = [r for r in rows if r.truth == truth]
    return pct_with_ci(sum(r.label == label for r in pool), len(pool))


def _key_measures(rows: list[Row]) -> list[str]:
    unsure = sum(r.label == "unsure" for r in rows)
    return [
        "| Measure | Result |",
        "|---|---|",
        "| Real errors called *misread* (the dangerous mistake; want 0) | "
        f"{_rate(rows, 'real_error', 'misread')} |",
        "| Misreads called *real error* (would blame the supplier for an OCR slip) | "
        f"{_rate(rows, 'misread', 'real_error')} |",
        f"| Misreads correctly called misread | {_rate(rows, 'misread', 'misread')} |",
        f"| Real errors correctly called real error | {_rate(rows, 'real_error', 'real_error')} |",
        f"| Left *unsure* (a human decides) | {pct_with_ci(unsure, len(rows))} |",
    ]


def to_markdown(r: dict[str, Any], config_note: str) -> str:
    rows: list[Row] = r["rows"]
    passed = [row for row in rows if not row.gated]
    out = [
        f"# Misread or real error? ({r['split']} split, {r['engine']})",
        "",
        f"Commit `{r['commit']}` · data `{r['data_dir']}` · 95% Wilson intervals in brackets.",
        config_note,
        "",
        f"{r['images']} image invoices; {r['with_findings']} raised at least one finding on "
        f"the extracted fields; {len(rows)} findings judged, with one blind re-read request "
        f"per invoice to `{r['model']}` (median {r['median_seconds']:.1f} s per request, "
        "RTX 4060 Laptop GPU).",
        "",
        "Truth: a finding whose code was injected into that invoice is a real error; any other "
        "finding came from extraction, so it is a misread. Counted before the human-extraction "
        f"gate: {len(passed)} of the {len(rows)} findings were on invoices that would have "
        "passed it.",
        "",
        "## Confusion table (rows: truth, columns: verdict)",
        "",
        "| Truth | n | misread | real_error | unsure |",
        "|---|---|---|---|---|",
    ]
    for truth in TRUTHS:
        pool = [row for row in rows if row.truth == truth]
        counts = Counter(row.label for row in pool)
        out.append(
            f"| {truth} | {len(pool)} | " + " | ".join(str(counts[x]) for x in LABELS) + " |"
        )
    out += ["", "## What matters", "", *_key_measures(rows)]
    out += ["", "### Only invoices that would have passed the gate", "", *_key_measures(passed)]
    out += [
        "",
        "## By finding code (truth → verdict counts)",
        "",
        "| Code | n | misread → misread | misread → real_error | misread → unsure | "
        "real → real_error | real → misread | real → unsure |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for code in sorted({row.code for row in rows}):
        c = Counter((row.truth, row.label) for row in rows if row.code == code)
        cells = [
            c[("misread", "misread")],
            c[("misread", "real_error")],
            c[("misread", "unsure")],
            c[("real_error", "real_error")],
            c[("real_error", "misread")],
            c[("real_error", "unsure")],
        ]
        out.append(f"| {code} | {sum(c.values())} | " + " | ".join(map(str, cells)) + " |")
    out.append("")
    return "\n".join(out)
