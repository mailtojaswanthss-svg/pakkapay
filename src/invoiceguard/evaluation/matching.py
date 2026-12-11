"""Rules + matching results on true fields (PLAN_v1.md, Part G2 "Matching").

Every invoice in the dataset is analysed in arrival order (history needs the
earlier ones); only the chosen split is scored.
"""

import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from invoiceguard.analysis import Analysis, analyze_dataset
from invoiceguard.evaluation.extraction import git_commit
from invoiceguard.evaluation.stats import pct_with_ci
from invoiceguard.generator.inject import HARD_CODES


def load_labels(data_dir: Path) -> dict[str, dict[str, Any]]:
    raw = json.loads((data_dir / "labels.json").read_text(encoding="utf-8"))
    return {entry["invoice_id"]: entry for entry in raw}


@dataclass
class MatchScore:
    tp: Counter[str] = field(default_factory=Counter)
    fn: Counter[str] = field(default_factory=Counter)
    fp_clean: Counter[str] = field(default_factory=Counter)  # raised on an invoice with no error
    fp_other: Counter[str] = field(default_factory=Counter)  # raised on a different injected error
    invoices: int = 0
    clean_n: int = 0
    clean_ok: int = 0
    po_ok: int = 0
    paid_n: int = 0
    paid_ok: int = 0
    unpaid_n: int = 0
    unpaid_ok: int = 0


def score(analyses: list[Analysis], labels: dict[str, dict[str, Any]], split: str) -> MatchScore:
    s = MatchScore()
    for a in analyses:
        label = labels[a.invoice.id]
        if label["split"] != split:
            continue
        s.invoices += 1
        hard = {e["code"] for e in label["errors"] if e["kind"] == "hard"}
        for code in hard:
            (s.tp if code in a.codes else s.fn)[code] += 1
        for code in a.codes - hard:
            (s.fp_other if label["errors"] else s.fp_clean)[code] += 1
        if not label["errors"]:
            s.clean_n += 1
            s.clean_ok += not a.codes
        s.po_ok += a.po.po is not None and a.po.po.id == label["true_po_id"]
        found = sorted(t.id for t in a.payment.txns)
        if label["true_payment_txn_ids"]:
            s.paid_n += 1
            s.paid_ok += found == sorted(label["true_payment_txn_ids"])
        else:
            s.unpaid_n += 1
            s.unpaid_ok += not found
    return s


def evaluate_matching(data_dir: Path, split: str) -> dict[str, Any]:
    analyses = analyze_dataset(data_dir)
    return {
        "commit": git_commit(),
        "split": split,
        "data_dir": data_dir.as_posix(),
        "score": score(analyses, load_labels(data_dir), split),
    }


def to_markdown(report: dict[str, Any], config_note: str) -> str:
    s: MatchScore = report["score"]
    out = [
        f"# Rules + matching results ({report['split']} split, true fields)",
        "",
        f"Commit `{report['commit']}` · data `{report['data_dir']}` · "
        "95% Wilson intervals in brackets.",
        config_note,
        "",
        "Exact rules, PO match, bank reconciliation and supplier history, run on the "
        "ground-truth fields of every invoice in arrival order. This measures the checks "
        "themselves, without OCR errors.",
        "",
        "## Matching",
        "",
        "| Measure | Result |",
        "|---|---|",
        f"| Invoices scored | {s.invoices} |",
        f"| Right PO found, top 1 (G4 ≥ 95%) | {pct_with_ci(s.po_ok, s.invoices)} |",
        f"| Paid invoices: exactly the right bank payments | {pct_with_ci(s.paid_ok, s.paid_n)} |",
        f"| Unpaid invoices: correctly left with no payment | "
        f"{pct_with_ci(s.unpaid_ok, s.unpaid_n)} |",
        f"| Clean invoices with no finding (G4 ≥ 98%) | {pct_with_ci(s.clean_ok, s.clean_n)} |",
        "",
        "## Detection per error type",
        "",
        "A finding raised on an invoice that carries a *different* injected error or soft "
        "pattern is listed separately from a false alarm on a clean invoice. Example: a "
        "near-duplicate that bills more than the PO allows is labelled NEAR_DUPLICATE, and "
        "the matcher raises PO_MISMATCH on it.",
        "",
        "| Code | Recall | False alarms on clean invoices | Raised on another error type |",
        "|---|---|---|---|",
    ]
    for code in HARD_CODES:
        tp, fn = s.tp[code], s.fn[code]
        out.append(
            f"| {code} | {pct_with_ci(tp, tp + fn)} | {s.fp_clean[code]} | {s.fp_other[code]} |"
        )
    out.append("")
    return "\n".join(out)
