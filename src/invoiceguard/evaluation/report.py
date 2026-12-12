"""Write eval/report.md from scores. Nothing in the report is typed by hand.

The output depends only on the scores and the run details passed in, so the same
data, settings and code give a byte-identical report (no timestamps, no timings).
"""

from collections.abc import Sequence
from dataclasses import dataclass

from invoiceguard.data_gen.truth import CaseType, Variant
from invoiceguard.domain import InvoiceStatus, format_rupees
from invoiceguard.evaluation.arms import ARM_MATCHER_ONLY, ARM_RULES_ONLY
from invoiceguard.evaluation.score import ArmScore
from invoiceguard.evaluation.stats import pct_with_ci

ARM_TITLES = {
    ARM_MATCHER_ONLY: "Matcher alone (reference)",
    ARM_RULES_ONLY: "1. Rules only (strong baseline)",
}
PENDING_ARMS = [
    ("2. LLM only, no verifier", "Phase 4"),
    ("3. Rules + LLM, no verifier", "Phase 4"),
    ("4. Rules + LLM + verifier (InvoiceGuard)", "Phase 5"),
]
STATUS_SHORT = {
    InvoiceStatus.MATCHED: "MATCHED",
    InvoiceStatus.NOT_IN_2B: "NOT_IN_2B",
    InvoiceStatus.SUPPLIER_3B_NOT_FILED: "3B_NOT_FILED",
    InvoiceStatus.TAX_MISMATCH: "TAX_MISMATCH",
    InvoiceStatus.DUPLICATE: "DUPLICATE",
    InvoiceStatus.WRONG_GSTIN: "WRONG_GSTIN",
    InvoiceStatus.CREDIT_NOTE: "CREDIT_NOTE",
    InvoiceStatus.UNRESOLVED: "UNRESOLVED",
}


@dataclass(frozen=True)
class RunInfo:
    batches: tuple[int, ...]
    heldout_included: bool
    seed: int
    manifest_sha256: str
    settings_sha256: str
    commit: str  # short hash, with "+uncommitted" when the tree had changes


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return lines


def _rate(pair: tuple[int, int]) -> str:
    correct, n = pair
    return f"{pct_with_ci(correct, n)} ({correct}/{n})" if n else "n/a (0 cases)"


def _headline(scores: Sequence[ArmScore]) -> list[str]:
    header = [
        "Arm",
        "Status right",
        "Action and amount right",
        "Fuzzy cases right",
        "Escalated",
        "Over-released",
        "GST wrongly held",
        "Sent to a person needlessly",
    ]
    rows = [
        [
            ARM_TITLES[s.arm],
            _rate((s.status_correct, s.n)),
            _rate((s.action_correct, s.n)),
            _rate(s.fuzzy),
            str(s.escalated),
            format_rupees(s.over_released_paise),
            format_rupees(s.gst_wrongly_held_paise),
            format_rupees(s.parked_paise),
        ]
        for s in scores
    ]
    rows += [[title, f"not built yet ({phase})", *[""] * 6] for title, phase in PENDING_ARMS]
    return _table(header, rows)


def _money(scores: Sequence[ArmScore]) -> list[str]:
    rows = [
        [
            ARM_TITLES[s.arm],
            f"{format_rupees(s.itc_found_paise)} of {format_rupees(s.itc_total_paise)}",
            f"{s.duplicates_blocked} of {s.duplicates_total} "
            f"({format_rupees(s.duplicate_paise_blocked)})",
            f"{s.only_2b_found} of {s.only_2b_total} found, {s.only_2b_flagged} flagged",
        ]
        for s in scores
    ]
    header = ["Arm", "ITC at risk found", "Duplicates blocked", "2B-only rows"]
    return _table(header, rows)


def _cases(scores: Sequence[ArmScore]) -> list[str]:
    rows = []
    for case in CaseType:
        totals = [s.by_case(case) for s in scores]
        if not any(n for _, n in totals):
            continue
        rows.append([case.value, *(_rate(t) for t in totals)])
    for variant in Variant:
        rows.append(
            [f"*all {variant.value} forms*", *(_rate(s.by_variant(variant)) for s in scores)]
        )
    return _table(["Case (recall)", *(ARM_TITLES[s.arm] for s in scores)], rows)


def _precision(scores: Sequence[ArmScore]) -> list[str]:
    rows = []
    for status in InvoiceStatus:
        pairs = [(s.predicted_correct[status], s.predicted_total[status]) for s in scores]
        if not any(n for _, n in pairs):
            continue
        rows.append([status.value, *(_rate(p) for p in pairs)])
    return _table(["Status given (precision)", *(ARM_TITLES[s.arm] for s in scores)], rows)


def _confusion(score: ArmScore) -> list[str]:
    used = [s for s in InvoiceStatus if any(score.confusion[(t, s)] for t in InvoiceStatus)]
    rows = []
    for true in InvoiceStatus:
        counts = [score.confusion[(true, pred)] for pred in used]
        if sum(counts):
            rows.append([STATUS_SHORT[true], *(str(c) if c else "·" for c in counts)])
    return _table(["Right ↓ / given →", *(STATUS_SHORT[s] for s in used)], rows)


def _exceptions(score: ArmScore) -> list[str]:
    if not score.exceptions:
        return ["None."]
    rows = [
        [e.invoice_id, e.status.value, e.note, e.correct_status.value]
        for e in sorted(score.exceptions, key=lambda e: e.invoice_id)
    ]
    return _table(["Invoice", "Status given", "Why", "Right status"], rows)


def render(scores: Sequence[ArmScore], info: RunInfo) -> str:
    batches = ", ".join(str(b) for b in info.batches)
    if info.heldout_included:
        scope = f"**Final run.** Batches scored: {batches}, including the held-out batch."
    else:
        scope = (
            f"**Draft: development batches {batches} only.** The held-out batch has not "
            "been run. These are the batches the rules were written and tuned on, so "
            "high scores here are expected and prove little. The honest numbers come "
            "from the single held-out run (PLAN.md, Part 6)."
        )
    by_arm = {s.arm: s for s in scores}
    lines = [
        "# Evaluation report",
        "",
        "> Written by `uv run invoiceguard evaluate`. Do not edit by hand. "
        "Synthetic data only; a demo, not tax advice.",
        "",
        scope,
        "",
        "## Run",
        "",
        *_table(
            ["Item", "Value"],
            [
                ["Batches", batches],
                ["Invoices scored per arm", str(scores[0].n if scores else 0)],
                ["Data seed", str(info.seed)],
                ["Dataset manifest (sha256)", f"`{info.manifest_sha256[:16]}`"],
                ["settings.yaml (sha256)", f"`{info.settings_sha256[:16]}`"],
                ["Code commit", f"`{info.commit}`"],
            ],
        ),
        "",
        "Rates show the share right, a Wilson 95% interval in brackets, and the counts.",
        "Amounts are on proposals, before a person approves anything. Within ₹"
        "1 of the right amount counts as right.",
        "",
        "## Arms",
        "",
        *_headline(scores),
        "",
        "- **Over-released:** money proposed for release above the right amount "
        "(a paid duplicate, or GST that should have been held).",
        "- **GST wrongly held:** GST held above the right hold.",
        "- **Sent to a person needlessly:** the right release on invoices that were "
        "escalated although the right action was not ESCALATE. Safe, but slow.",
        "",
        "## Money and exceptions",
        "",
        *_money(scores),
        "",
        "## Recall by case",
        "",
        *_cases(scores),
        "",
        "## Precision by status given",
        "",
        *_precision(scores),
        "",
    ]
    if ARM_RULES_ONLY in by_arm:
        rules = by_arm[ARM_RULES_ONLY]
        lines += [
            "## Confusion matrix: rules only",
            "",
            *_confusion(rules),
            "",
            "## Exceptions: rules only",
            "",
            *_exceptions(rules),
            "",
        ]
    lines += [
        "## Hypotheses (PLAN.md, Part 6)",
        "",
        "E1 to E4 compare the model arms with each other and with arm 1. "
        "They can't be tested until arms 2 to 4 exist (Phases 4 and 5).",
        "",
        "## Not measured yet",
        "",
        "- Throughput, model cost and latency (they matter once a model is in the loop).",
        "- Calibration by confidence band (the resolver reports confidence).",
        "- Bound violations and double payments (policy bounds and payouts, Phases 6–10).",
        "",
    ]
    return "\n".join(lines)
