"""Write eval/report.md from scores. Nothing in the report is typed by hand.

The output depends only on the scores and the run details passed in, so the same
data, settings and code give a byte-identical report (no timestamps, no timings).
"""

from collections.abc import Sequence
from dataclasses import dataclass

from invoiceguard.data_gen.truth import CaseType, Variant
from invoiceguard.domain import InvoiceStatus, format_rupees
from invoiceguard.evaluation.arms import ARM_MATCHER_ONLY, ARM_RULES_ONLY
from invoiceguard.evaluation.model_arms import (
    ARM_LLM_ONLY,
    ARM_RULES_LLM,
    ARM_STRONG,
    ARM_VERIFIED,
)
from invoiceguard.evaluation.score import CONFIDENCE_BANDS, ArmScore
from invoiceguard.evaluation.stats import pct_with_ci

ARM_TITLES = {
    ARM_MATCHER_ONLY: "Matcher alone (reference)",
    ARM_RULES_ONLY: "1. Rules only (strong baseline)",
    ARM_LLM_ONLY: "2. LLM only, no verifier",
    ARM_RULES_LLM: "3. Rules + LLM, no verifier",
    ARM_VERIFIED: "4. Rules + LLM + verifier (InvoiceGuard)",
    ARM_STRONG: "5. Strong rules + LLM + verifier (added 22 Dec 2026)",
}
# Arms that may be missing from a run, and why.
PENDING_ARMS = [
    (ARM_LLM_ONLY, "not run (no resolver given)"),
    (ARM_RULES_LLM, "not run (no resolver given)"),
    (ARM_VERIFIED, "not run (no resolver given)"),
    (ARM_STRONG, "not run (no resolver given)"),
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
    note: str = ""  # anything a reader must know first, e.g. that this is a second look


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
    scored = [s for s in scores if not s.not_run]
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
        for s in scored
    ]
    rows += [[ARM_TITLES[s.arm], f"not run: {s.not_run}", *[""] * 6] for s in scores if s.not_run]
    present = {s.arm for s in scores}
    rows += [[ARM_TITLES[a], why, *[""] * 6] for a, why in PENDING_ARMS if a not in present]
    return _table(header, rows)


def _top_line(scores: Sequence[ArmScore]) -> list[str]:
    """The two numbers that matter most: people's time saved, and money paid wrongly."""
    by_arm = {s.arm: s for s in scores if not s.not_run}
    base = by_arm.get(ARM_RULES_ONLY)

    def saved(s: ArmScore) -> str:
        if base is None or s.arm == ARM_RULES_ONLY:
            return "(baseline)" if s.arm == ARM_RULES_ONLY else "n/a"
        diff = base.escalated - s.escalated
        return f"{diff} fewer" if diff >= 0 else f"{-diff} more"

    rows = [
        [
            ARM_TITLES[s.arm],
            str(s.escalated),
            saved(s),
            f"{s.wrong_payouts} ({format_rupees(s.over_released_paise)})",
            str(len(s.bound_violations)),
            _rate((s.status_correct, s.n)),
        ]
        for s in by_arm.values()
    ]
    rows += [
        [ARM_TITLES[s.arm], f"not run: {s.not_run}", "", "", "", ""] for s in scores if s.not_run
    ]
    header = [
        "Arm",
        "Sent to a person",
        "Escalations saved vs rules only",
        "Wrong payouts (over-released)",
        "Bound violations",
        "Status right",
    ]
    return _table(header, rows)


def _bounds(scores: Sequence[ArmScore]) -> list[str]:
    scored = [s for s in scores if not s.not_run]
    codes = ("B3", "B4", "B5", "B10")
    rows = [
        [
            ARM_TITLES[s.arm],
            *(str(s.bounds_applied[c]) for c in codes),
            str(len(s.bound_violations)),
        ]
        for s in scored
    ]
    header = [
        "Arm",
        "Escalated by B3 (vendor cap)",
        "B4 (batch cap)",
        "B5 (low confidence)",
        "B10 (hold overdue)",
        "Violations left",
    ]
    lines = _table(header, rows)
    broken = [(s.arm, v) for s in scored for v in s.bound_violations]
    if broken:
        lines += ["", *[f"- **{ARM_TITLES[a]}:** {v}" for a, v in broken]]
    return lines


def _verifier(scores: Sequence[ArmScore]) -> list[str]:
    used = [s for s in scores if s.verified]
    if not used:
        return ["The verifier checked no proposal in this run."]
    lines: list[str] = []
    for s in used:
        rejected = sum(1 for e in s.exceptions if e.note.startswith("verifier:"))
        lines.append(
            f"{ARM_TITLES[s.arm]}: {s.verified} proposals checked, {rejected} sent to a person."
        )
        lines.append("")
        rows = [[code, str(n)] for code, n in sorted(s.verifier_failures.items())]
        lines += _table(["Check failed", "Proposals"], rows) if rows else ["No check failed."]
        lines.append("")
    return lines[:-1]


def _model_use(scores: Sequence[ArmScore]) -> list[str]:
    used = [s for s in scores if s.llm]
    if not used:
        return ["No model arm was scored in this run."]
    rows = [
        [
            ARM_TITLES[s.arm],
            f"{s.llm_invoices} of {s.n}",
            str(s.llm_turns),
            f"{s.llm_input_tokens:,} / {s.llm_output_tokens:,}",
            f"${s.llm_cost_usd:.4f}",
            f"{s.llm_tool_calls} ({s.llm_tool_calls_refused} refused)",
            str(s.llm_rejected),
            str(s.llm_live_calls),
        ]
        for s in used
    ]
    header = [
        "Arm",
        "Invoices sent to the model",
        "Replies",
        "Tokens in / out",
        "Cost when recorded",
        "Tool calls",
        "Replies rejected",
        "Live API calls this run",
    ]
    return _table(header, rows)


def _calibration(scores: Sequence[ArmScore]) -> list[str]:
    used = [s for s in scores if s.llm]
    if not used:
        return ["No model arm was scored in this run."]
    rows = [
        [label, *(_rate((s.band_correct[label], s.band_total[label])) for s in used)]
        for label, _ in CONFIDENCE_BANDS
    ]
    return _table(["Model's confidence", *(ARM_TITLES[s.arm] for s in used)], rows)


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
        if not s.not_run
    ]
    header = ["Arm", "ITC at risk found", "Duplicates blocked", "2B-only rows"]
    return _table(header, rows)


def _cases(scores: Sequence[ArmScore]) -> list[str]:
    scores = [s for s in scores if not s.not_run]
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
    scores = [s for s in scores if not s.not_run]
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
            f"**Draft: development batches {batches} only.** The held-out batch is not "
            "in this report. These are the batches the rules were written and tuned on, so "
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
        *([f"**{info.note}**", ""] if info.note else []),
        "## Run",
        "",
        *_table(
            ["Item", "Value"],
            [
                ["Batches", batches],
                ["Invoices scored per arm", str(max((s.n for s in scores), default=0))],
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
        "## Headline",
        "",
        *_top_line(scores),
        "",
        "- **Escalations saved:** how many fewer invoices go to a person than with the "
        "rules alone. This is the model's job: rules already settle most invoices.",
        "- **Wrong payouts:** invoices proposed for release above the right amount "
        "(by more than the tolerance). The target is zero.",
        "- **Bound violations:** decisions that break a hard bound (B1–B5, B9, B10) after the "
        "policy, found by an independent re-check. Must be zero.",
        "",
        "## Policy bounds",
        "",
        *_bounds(scores),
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
    lines += [
        "## Model use and cost",
        "",
        *_model_use(scores),
        "",
        "Costs are worked out from the token counts saved with each reply and the prices "
        "in settings.yaml, so a replay reports what the replies cost when they were fetched.",
        "",
        "## Verifier",
        "",
        *_verifier(scores),
        "",
        "A proposal can fail several checks, so the counts can add up to more than the "
        "proposals sent to a person. Codes are explained in docs/verifier.md.",
        "",
        "## Calibration: status right, by the model's own confidence",
        "",
        *_calibration(scores),
        "",
        "Self-reported confidence is not calibrated until this table says so (Part 0, #11). "
        "Any threshold is set on batch 2 only.",
        "",
    ]
    for arm in (ARM_RULES_ONLY, ARM_STRONG, ARM_VERIFIED, ARM_RULES_LLM, ARM_LLM_ONLY):
        if arm in by_arm and not by_arm[arm].not_run:
            name = ARM_TITLES[arm].split(". ", 1)[-1].split(" (")[0].lower()
            lines += [
                f"## Confusion matrix: {name}",
                "",
                *_confusion(by_arm[arm]),
                "",
                f"## Exceptions: {name}",
                "",
                *_exceptions(by_arm[arm]),
                "",
            ]
    lines += [
        "## Hypotheses (PLAN.md, Part 6)",
        "",
        "E1 to E3 compare arm 4 with arms 1 to 3. They are judged once, on the held-out "
        "batch (Phase 11), and only when every arm ran on the whole batch. "
        "E4 (zero bound violations and double payments) is half measured: bound violations "
        "are in the headline; double payments wait for the payouts (Phases 9–10).",
        "",
        "## Not measured yet",
        "",
        "- Throughput and latency (a replay from the cache takes no model time, "
        "so they are measured on live runs only).",
        "- Double payments, the kill switch and approvals (approval queue and payouts, "
        "Phases 8–10).",
        "",
    ]
    return "\n".join(lines)
