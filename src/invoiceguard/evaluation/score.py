"""Score an arm's proposals against the right answers (PLAN.md, Part 6).

Everything here is a count or a sum of paise, so scores from several batches add
up exactly. Rates and intervals are worked out only when the report is written.
"""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

from invoiceguard.data_gen.files import BatchData
from invoiceguard.data_gen.truth import CaseType, GroundTruth, Gstr2bOnlyTruth, Variant
from invoiceguard.domain import Action, InvoiceStatus, Paise
from invoiceguard.evaluation.arms import ArmRun
from invoiceguard.policy import Decision

# One arm's run on one batch, with what it is scored against.
Scored = tuple[ArmRun, BatchData, list[GroundTruth], list[Gstr2bOnlyTruth]]

FUZZY_CASES = frozenset({CaseType.INVOICE_NUMBER_TYPO, CaseType.SPLIT_OR_CREDIT_NOTE})
# Confidence bands for calibration (Part 0, #11): (label, lowest confidence in the band).
CONFIDENCE_BANDS = (("0.9–1.0", 0.9), ("0.7–0.9", 0.7), ("0.5–0.7", 0.5), ("below 0.5", 0.0))


def confidence_band(confidence: float) -> str:
    return next(label for label, low in CONFIDENCE_BANDS if confidence >= low)


@dataclass(frozen=True)
class Exception_:
    invoice_id: str
    status: InvoiceStatus
    note: str
    correct_status: InvoiceStatus


@dataclass
class ArmScore:
    """Raw counts for one arm over one or more batches."""

    arm: str
    batches: list[int] = field(default_factory=list)
    n: int = 0
    status_correct: int = 0
    action_correct: int = 0
    case_correct: Counter[tuple[CaseType, Variant]] = field(default_factory=Counter)
    case_total: Counter[tuple[CaseType, Variant]] = field(default_factory=Counter)
    predicted_correct: Counter[InvoiceStatus] = field(default_factory=Counter)
    predicted_total: Counter[InvoiceStatus] = field(default_factory=Counter)
    confusion: Counter[tuple[InvoiceStatus, InvoiceStatus]] = field(default_factory=Counter)
    escalated: int = 0
    wrong_payouts: int = 0  # invoices proposed for more release than the right amount
    over_released_paise: Paise = 0  # released more than the right amount
    gst_wrongly_held_paise: Paise = 0  # held more GST than the right amount
    parked_paise: Paise = 0  # right release, sent to a person instead
    itc_found_paise: Paise = 0  # ITC at risk on invoices given the right status
    itc_total_paise: Paise = 0
    duplicates_blocked: int = 0
    duplicates_total: int = 0
    duplicate_paise_blocked: Paise = 0
    only_2b_flagged: int = 0  # rows the arm says nobody booked
    only_2b_found: int = 0  # ... that really are 2B-only rows
    only_2b_total: int = 0
    exceptions: list[Exception_] = field(default_factory=list)
    not_run: str = ""  # why the arm produced no scores (e.g. no cached model replies)
    # Model arms only. Costs are as recorded when the replies were fetched.
    llm: bool = False
    llm_invoices: int = 0
    llm_turns: int = 0
    llm_live_calls: int = 0
    llm_input_tokens: int = 0
    llm_output_tokens: int = 0
    llm_cost_usd: float = 0.0
    llm_tool_calls: int = 0
    llm_tool_calls_refused: int = 0
    llm_rejected: int = 0
    band_correct: Counter[str] = field(default_factory=Counter)
    band_total: Counter[str] = field(default_factory=Counter)
    # Arm 4 only: proposals checked, and how many each verifier code failed.
    verified: int = 0
    verifier_failures: Counter[str] = field(default_factory=Counter)
    # The policy: bounds that escalated a decision, and any bound left broken (must be none).
    bounds_applied: Counter[str] = field(default_factory=Counter)
    bound_violations: list[str] = field(default_factory=list)

    @property
    def fuzzy(self) -> tuple[int, int]:
        """(correct, total) over the cases that need fuzzy matching."""
        keys = [k for k in self.case_total if k[0] in FUZZY_CASES]
        return sum(self.case_correct[k] for k in keys), sum(self.case_total[k] for k in keys)

    def by_case(self, case: CaseType) -> tuple[int, int]:
        keys = [k for k in self.case_total if k[0] is case]
        return sum(self.case_correct[k] for k in keys), sum(self.case_total[k] for k in keys)

    def by_variant(self, variant: Variant) -> tuple[int, int]:
        keys = [k for k in self.case_total if k[1] is variant]
        return sum(self.case_correct[k] for k in keys), sum(self.case_total[k] for k in keys)


def _action_right(d: Decision, label: GroundTruth, tolerance: Paise) -> bool:
    return (
        d.action is label.correct_action
        and abs(d.release_paise - label.correct_release_paise) <= tolerance
        and abs(d.hold_paise - label.correct_hold_paise) <= tolerance
    )


def score_runs(
    arm: str,
    runs: Iterable[Scored],
    tolerance: Paise,
) -> ArmScore:
    """Add up one arm's results over several batches."""
    s = ArmScore(arm=arm)
    for run, data, labels, only_2b in runs:
        assert run.arm == arm and run.batch == data.info.batch
        s.batches.append(run.batch)
        truth = {label.invoice_id: label for label in labels}
        totals = {i.invoice_id: i.total_paise for i in data.register}
        assert set(truth) == {d.invoice_id for d in run.decisions}, "one decision per invoice"
        for d in run.decisions:
            _add(s, d, truth[d.invoice_id], totals[d.invoice_id], tolerance)
        if run.llm is not None:
            _add_llm(s, run, truth)
        s.verified += run.verified
        s.bound_violations += [f"batch {run.batch}: {v}" for v in run.bound_violations]
        s.bounds_applied.update(b for d in run.decisions for b in d.bounds)
        s.verifier_failures.update(dict(run.verifier_failures))
        flagged = set(run.unclaimed_row_ids)
        real = {r.row_id for r in only_2b}
        s.only_2b_flagged += len(flagged)
        s.only_2b_found += len(flagged & real)
        s.only_2b_total += len(real)
    return s


def _add(s: ArmScore, d: Decision, label: GroundTruth, total: Paise, tolerance: Paise) -> None:
    right = d.status is label.correct_status
    key = (label.case_type, label.variant)
    s.n += 1
    s.status_correct += right
    s.case_total[key] += 1
    s.case_correct[key] += right
    s.predicted_total[d.status] += 1
    s.predicted_correct[d.status] += right
    s.confusion[(label.correct_status, d.status)] += 1
    s.action_correct += _action_right(d, label, tolerance)

    s.over_released_paise += max(0, d.release_paise - label.correct_release_paise)
    s.wrong_payouts += d.release_paise > label.correct_release_paise + tolerance
    s.gst_wrongly_held_paise += max(0, d.hold_paise - label.correct_hold_paise)
    if d.action is Action.ESCALATE:
        s.escalated += 1
        s.exceptions.append(Exception_(d.invoice_id, d.status, d.note, label.correct_status))
        if label.correct_action is not Action.ESCALATE:
            s.parked_paise += label.correct_release_paise

    s.itc_total_paise += label.itc_at_risk_paise
    if right:
        s.itc_found_paise += label.itc_at_risk_paise
    if label.correct_status is InvoiceStatus.DUPLICATE:
        s.duplicates_total += 1
        if d.action is Action.BLOCK:
            s.duplicates_blocked += 1
            s.duplicate_paise_blocked += total


def _add_llm(s: ArmScore, run: ArmRun, truth: dict[str, GroundTruth]) -> None:
    assert run.llm is not None
    st = run.llm
    s.llm = True
    s.llm_invoices += st.invoices
    s.llm_turns += st.turns
    s.llm_live_calls += st.live_calls
    s.llm_input_tokens += st.input_tokens
    s.llm_output_tokens += st.output_tokens
    s.llm_cost_usd += st.cost_usd
    s.llm_tool_calls += st.tool_calls
    s.llm_tool_calls_refused += st.tool_calls_refused
    s.llm_rejected += st.rejected
    status = {d.invoice_id: d.status for d in run.decisions}
    for invoice_id, confidence in st.confidence:
        band = confidence_band(confidence)
        s.band_total[band] += 1
        s.band_correct[band] += status[invoice_id] is truth[invoice_id].correct_status
