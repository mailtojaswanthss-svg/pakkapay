"""The evaluation harness: the rules-only fallbacks, scoring, and the report.

The held-out batch is never scored here; one test checks that it is refused.
"""

import json
from datetime import timedelta
from pathlib import Path

import pytest
from builders import AS_OF, DAY, TAXABLE, V_IN, batch, fast_guard, filing, invoice, row

from invoiceguard.agent.backend import Request, Turn, Usage
from invoiceguard.agent.cache import ReplyCache
from invoiceguard.agent.resolver import Resolver
from invoiceguard.config import load_rate_table, load_settings, load_state_codes
from invoiceguard.data_gen.files import BatchData, load_batch
from invoiceguard.data_gen.generate import generate_dataset
from invoiceguard.data_gen.truth import CaseType, GroundTruth, Gstr2bOnlyTruth, Variant
from invoiceguard.domain import Action, InvoiceStatus, rupees
from invoiceguard.evaluation.arms import (
    ARM_MATCHER_ONLY,
    ARM_RULES_ONLY,
    ArmRun,
    matcher_only,
    rules_only,
)
from invoiceguard.evaluation.model_arms import (
    ARM_LLM_ONLY,
    ARM_RULES_LLM,
    ARM_STRONG,
    ARM_VERIFIED,
    model_arms,
)
from invoiceguard.evaluation.report import RunInfo, render
from invoiceguard.evaluation.run import HeldOutRefused, evaluate
from invoiceguard.evaluation.score import score_runs
from invoiceguard.matcher import match_batch
from invoiceguard.policy import Decision

S = InvoiceStatus
CFG = load_settings()
STATE_CODES = load_state_codes()


def rules(data: BatchData) -> dict[str, Decision]:
    run = rules_only(data, match_batch(data, CFG.matcher, STATE_CODES), CFG)
    return {d.invoice_id: d for d in run.decisions}


# --- the rules-only fallbacks ------------------------------------------------------


def test_typo_fallback_takes_a_lone_same_amount_row() -> None:
    d = rules(batch([invoice("I1", "INV-1O0")], [row("R1", "INV-100")]))["I1"]
    assert (d.status, d.action, d.row_ids) == (S.MATCHED, Action.RELEASE_FULL, ("R1",))
    assert d.note.startswith("fallback")


def test_typo_fallback_wants_the_same_date() -> None:
    # A contract vendor's unbooked delivery: same amount, similar number, other day.
    data = batch([invoice("I1", "INV-189")], [row("R1", "INV-199", day=DAY + timedelta(days=2))])
    d = rules(data)["I1"]
    assert (d.status, d.action) == (S.UNRESOLVED, Action.ESCALATE)


def test_typo_fallback_still_respects_3b() -> None:
    data = batch([invoice("I1", "INV-1O0")], [row("R1", "INV-100")], filings=[filing(V_IN, None)])
    assert rules(data)["I1"].status is S.SUPPLIER_3B_NOT_FILED


def test_typo_fallback_notices_a_credit_note_under_the_rows_number() -> None:
    rows = [
        row("R1", "INV-100"),
        row("R2", "CN-1", taxable=rupees(4_000), credit_note_for="INV-100"),
    ]
    d = rules(batch([invoice("I1", "INV-1O0")], rows))["I1"]
    assert (d.status, d.action, d.release_paise) == (S.CREDIT_NOTE, Action.ESCALATE, 0)
    assert d.row_ids == ("R1", "R2")


def test_two_same_amount_rows_go_to_a_person() -> None:
    data = batch([invoice("I1", "INV-1O0")], [row("R1", "INV-100"), row("R2", "INV-101")])
    d = rules(data)["I1"]
    assert (d.status, d.action) == (S.UNRESOLVED, Action.ESCALATE)


def test_dissimilar_number_is_not_taken_as_a_typo() -> None:
    d = rules(batch([invoice("I1", "AB-1")], [row("R1", "ZZZZ-98765")]))["I1"]
    assert d.status is S.UNRESOLVED


def test_not_found_with_no_same_amount_row_holds_the_gst() -> None:
    data = batch([invoice("I1", "INV-1")], [row("R1", "INV-9", taxable=rupees(77))])
    d = rules(data)["I1"]
    assert (d.status, d.action, d.hold_paise) == (
        S.NOT_IN_2B,
        Action.RELEASE_WITH_GST_HOLD,
        invoice("I1", "INV-1").tax_paise,
    )


def test_split_fallback_takes_the_one_set_that_adds_up() -> None:
    part = rupees(4000)
    rows = [
        row("R1", "INV-1", taxable=TAXABLE - part),
        row("R2", "INV-2", taxable=part),
        row("R3", "INV-3", taxable=rupees(999)),
    ]
    d = rules(batch([invoice("I1", "INV-1")], rows))["I1"]
    assert (d.status, d.row_ids) == (S.MATCHED, ("R1", "R2"))


def test_split_with_two_sets_that_add_up_goes_to_a_person() -> None:
    part = rupees(4000)
    rows = [
        row("R1", "INV-1", taxable=TAXABLE - part),
        row("R2", "INV-2", taxable=part),
        row("R3", "INV-3", taxable=part),
    ]
    assert rules(batch([invoice("I1", "INV-1")], rows))["I1"].status is S.UNRESOLVED


def test_fallback_never_reuses_a_claimed_row() -> None:
    # I2 matches R1 exactly; I1's typo must not take R1 as well.
    data = batch([invoice("I1", "INV-1O0"), invoice("I2", "INV-100")], [row("R1", "INV-100")])
    decisions = rules(data)
    assert decisions["I2"].row_ids == ("R1",)
    assert decisions["I1"].row_ids == ()


def test_matcher_only_escalates_whatever_is_unresolved() -> None:
    data = batch([invoice("I1", "INV-1O0")], [row("R1", "INV-100")])
    run = matcher_only(data, match_batch(data, CFG.matcher, STATE_CODES), CFG)
    assert run.decisions[0].action is Action.ESCALATE
    assert run.unclaimed_row_ids == ("R1",)


# --- scoring ---------------------------------------------------------------------


def _label(inv_id: str, status: InvoiceStatus, action: Action, **kw: object) -> GroundTruth:
    fields: dict[str, object] = {
        "invoice_id": inv_id,
        "batch": 1,
        "case_type": CaseType.CLEAN,
        "variant": Variant.SEEN,
        "detail": "x",
        "correct_status": status,
        "correct_action": action,
        "correct_hold_paise": 0,
        "correct_release_paise": 0,
        "itc_at_risk_paise": 0,
    }
    return GroundTruth.model_validate(fields | kw)


def _decision(inv_id: str, status: InvoiceStatus, action: Action, **kw: object) -> Decision:
    fields: dict[str, object] = {
        "invoice_id": inv_id,
        "status": status,
        "action": action,
        "hold_paise": 0,
        "release_paise": 0,
    }
    return Decision.model_validate(fields | kw)


def test_scoring_counts_money_both_ways() -> None:
    data = batch([invoice(i, f"INV-{n}") for n, i in enumerate(["A", "B", "C", "D"], 1)], [])
    decisions = (
        # A: a duplicate released in full -> over-released
        _decision("A", S.MATCHED, Action.RELEASE_FULL, release_paise=500),
        # B: GST held although it should be released -> wrongly held
        _decision("B", S.NOT_IN_2B, Action.RELEASE_WITH_GST_HOLD, hold_paise=90, release_paise=410),
        # C: escalated although it should be released -> parked
        _decision("C", S.UNRESOLVED, Action.ESCALATE),
        # D: right
        _decision("D", S.DUPLICATE, Action.BLOCK),
    )
    labels = [
        _label("A", S.DUPLICATE, Action.BLOCK, case_type=CaseType.DUPLICATE),
        _label("B", S.MATCHED, Action.RELEASE_FULL, correct_release_paise=500),
        _label(
            "C",
            S.NOT_IN_2B,
            Action.RELEASE_WITH_GST_HOLD,
            correct_hold_paise=90,
            correct_release_paise=410,
            itc_at_risk_paise=90,
        ),
        _label("D", S.DUPLICATE, Action.BLOCK, case_type=CaseType.DUPLICATE),
    ]
    run = ArmRun(arm="x", batch=1, decisions=decisions, unclaimed_row_ids=("r1", "r2"))
    only_2b = [Gstr2bOnlyTruth(row_id="r2", batch=1), Gstr2bOnlyTruth(row_id="r3", batch=1)]
    s = score_runs("x", [(run, data, labels, only_2b)], tolerance=100)

    assert (s.n, s.status_correct, s.action_correct) == (4, 1, 1)
    assert s.over_released_paise == 500
    assert s.gst_wrongly_held_paise == 90
    assert s.parked_paise == 410
    assert s.escalated == 1 and s.exceptions[0].invoice_id == "C"
    assert (s.itc_found_paise, s.itc_total_paise) == (0, 90)
    assert (s.duplicates_blocked, s.duplicates_total) == (1, 2)
    assert (s.only_2b_flagged, s.only_2b_found, s.only_2b_total) == (2, 1, 2)
    assert s.by_case(CaseType.DUPLICATE) == (1, 2)


def test_scoring_needs_one_decision_per_invoice() -> None:
    data = batch([invoice("A", "INV-1")], [])
    run = ArmRun(arm="x", batch=1, decisions=(), unclaimed_row_ids=())
    with pytest.raises(AssertionError):
        score_runs("x", [(run, data, [_label("A", S.MATCHED, Action.RELEASE_FULL)], [])], 100)


def test_amount_within_tolerance_counts_as_right() -> None:
    data = batch([invoice("A", "INV-1")], [])
    label = _label("A", S.MATCHED, Action.RELEASE_FULL, correct_release_paise=1000)
    for released, right in ((1100, True), (1101, False)):
        d = _decision("A", S.MATCHED, Action.RELEASE_FULL, release_paise=released)
        run = ArmRun(arm="x", batch=1, decisions=(d,), unclaimed_row_ids=())
        assert score_runs("x", [(run, data, [label], [])], 100).action_correct == right


# --- the harness on the development batches -------------------------------------


@pytest.fixture(scope="module")
def dataset(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("dataset")
    generate_dataset(CFG.data_gen, load_rate_table(), out)
    return out


INFO = RunInfo(
    batches=(1, 2),
    heldout_included=False,
    seed=CFG.data_gen.seed,
    manifest_sha256="0" * 64,
    settings_sha256="1" * 64,
    commit="abc1234",
)


def test_heldout_batch_is_refused(dataset: Path) -> None:
    with pytest.raises(HeldOutRefused):
        evaluate(dataset, [CFG.data_gen.heldout_batch], CFG)


def test_dev_batches_score_and_report(dataset: Path) -> None:
    scores = evaluate(dataset, [1, 2], CFG)
    by_arm = {s.arm: s for s in scores}
    rules_score, matcher_score = by_arm[ARM_RULES_ONLY], by_arm[ARM_MATCHER_ONLY]
    # Tuned on these batches: whatever it gets wrong, it must get wrong safely.
    assert rules_score.n == 400
    wrong_and_decided = {
        (right, given): n
        for (right, given), n in rules_score.confusion.items()
        if right is not given and given is not S.UNRESOLVED
    }
    assert wrong_and_decided == {}  # every miss is an escalation, never a wrong call
    assert rules_score.over_released_paise == 0
    assert rules_score.gst_wrongly_held_paise == 0
    assert matcher_score.status_correct < rules_score.status_correct
    assert matcher_score.over_released_paise == 0  # escalating is never over-releasing

    report = render(scores, INFO)
    assert report == render(scores, INFO)  # deterministic
    assert "Draft: development batches 1, 2 only" in report
    assert "not run (no resolver given)" in report
    assert "| 4. Rules + LLM + verifier (InvoiceGuard) | not run (no resolver given)" in report
    assert "## Headline" in report and rules_score.wrong_payouts == 0
    assert f"({rules_score.status_correct}/400)" in report


def test_final_report_says_so() -> None:
    final = RunInfo(**{**INFO.__dict__, "heldout_included": True, "batches": (1, 2, 3)})
    noted = RunInfo(**{**final.__dict__, "note": "A second look."})
    assert "**A second look.**" in render([], noted)
    assert "**Final run.**" in render([], final)


def test_late_3b_is_not_filed_by_the_run_date() -> None:
    # The baseline uses the same filing check as the matcher.
    late = filing(V_IN, AS_OF + timedelta(days=1))
    data = batch([invoice("I1", "INV-1O0")], [row("R1", "INV-100")], filings=[late])
    assert rules(data)["I1"].status is S.SUPPLIER_3B_NOT_FILED


# --- the model arms, with a fake model -------------------------------------------


class _Unsure:
    """A fake model that reads nothing and always answers CANNOT_DECIDE."""

    name = "fake"
    status, reason, confidence = "CANNOT_DECIDE", "AMBIGUOUS", 0.3

    def __init__(self) -> None:
        self.calls = 0

    def turn(self, request: Request, raw_history: list[object]) -> tuple[Turn, None]:
        self.calls += 1
        invoice_id = json.loads(request.prompt.splitlines()[1])["invoice_id"]
        body = {
            "invoice_id": invoice_id,
            "proposed_status": self.status,
            "matched_row_ids": [],
            "evidence": [],
            "reason_code": self.reason,
            "confidence": self.confidence,
        }
        usage = Usage(input_tokens=100, output_tokens=10)
        return Turn(
            stop_reason="end_turn", text=json.dumps(body), tool_requests=[], usage=usage, model="f"
        ), None


def test_model_arms_score_and_replay(dataset: Path, tmp_path: Path) -> None:
    backend = _Unsure()
    live = Resolver(
        CFG,
        ReplyCache(tmp_path),
        backend=backend,
        live=True,
        provider="claude",
        guard=fast_guard(CFG.resolver.providers["claude"].limits),
    )
    by_arm = {s.arm: s for s in evaluate(dataset, [1], CFG, resolver=live)}
    llm, mixed, matcher = by_arm[ARM_LLM_ONLY], by_arm[ARM_RULES_LLM], by_arm[ARM_MATCHER_ONLY]
    assert llm.llm_invoices == llm.n == 200
    unresolved = sum(1 for e in matcher.exceptions if e.status is S.UNRESOLVED)
    assert mixed.llm_invoices == unresolved
    # The model gave up everywhere, so arm 3 is the matcher with the same escalations.
    assert mixed.status_correct == matcher.status_correct
    assert mixed.over_released_paise == llm.over_released_paise == 0
    assert llm.band_total["below 0.5"] == 200 and llm.llm_live_calls == 200
    assert llm.llm_cost_usd == pytest.approx(200 * (100 * 0.10 + 10 * 0.50) / 1e6)

    replay = Resolver(CFG, ReplyCache(tmp_path), provider="claude")
    again = {s.arm: s for s in evaluate(dataset, [1], CFG, resolver=replay)}
    assert again[ARM_LLM_ONLY].llm_live_calls == 0
    assert again[ARM_LLM_ONLY].llm_cost_usd == llm.llm_cost_usd  # cost as recorded
    assert again[ARM_RULES_LLM].status_correct == mixed.status_correct

    report = render(list(by_arm.values()), INFO)
    assert "| 3. Rules + LLM, no verifier | " in report
    assert "## Model use and cost" in report and "## Calibration" in report


def test_model_arms_without_saved_replies_are_not_run(dataset: Path, tmp_path: Path) -> None:
    scores = evaluate(dataset, [1], CFG, resolver=Resolver(CFG, ReplyCache(tmp_path)))
    by_arm = {s.arm: s for s in scores}
    assert by_arm[ARM_LLM_ONLY].not_run.startswith("batch 1: no saved reply")
    assert by_arm[ARM_RULES_ONLY].n == 200  # the other arms still run
    assert "not run: batch 1: no saved reply" in render(scores, INFO)


class _Reckless(_Unsure):
    """A fake model that calls every invoice MATCHED, very sure, with no rows or evidence."""

    status, reason, confidence = "MATCHED", "EXACT_AGREEMENT", 0.99


def test_the_verifier_stops_a_reckless_model(dataset: Path, tmp_path: Path) -> None:
    resolver = Resolver(
        CFG,
        ReplyCache(tmp_path),
        backend=_Reckless(),
        live=True,
        provider="claude",
        guard=fast_guard(CFG.resolver.providers["claude"].limits),
    )
    by_arm = {s.arm: s for s in evaluate(dataset, [1], CFG, resolver=resolver)}
    unverified, verified = by_arm[ARM_RULES_LLM], by_arm[ARM_VERIFIED]
    assert unverified.wrong_payouts > 0  # without the verifier, "matched" releases money
    assert verified.wrong_payouts == 0 and verified.over_released_paise == 0
    assert verified.verified == verified.llm_invoices == unverified.llm_invoices
    assert verified.verifier_failures["V_TOTALS"] == verified.verified
    assert verified.llm_live_calls == 0  # arm 4 reuses arm 3's saved replies
    report = render(list(by_arm.values()), INFO)
    assert "## Verifier" in report and "| V_TOTALS |" in report


def test_only_the_chosen_model_arms_run(dataset: Path, tmp_path: Path) -> None:
    backend = _Unsure()
    resolver = Resolver(
        CFG,
        ReplyCache(tmp_path),
        backend=backend,
        live=True,
        provider="claude",
        guard=fast_guard(CFG.resolver.providers["claude"].limits),
    )
    scores = evaluate(dataset, [1], CFG, resolver=resolver, model_arm_names=[ARM_RULES_LLM])
    by_arm = {s.arm: s for s in scores}
    assert by_arm[ARM_LLM_ONLY].not_run == "not selected for this run"
    assert by_arm[ARM_RULES_LLM].not_run == "" and by_arm[ARM_RULES_LLM].n == 200
    assert by_arm[ARM_RULES_ONLY].n == 200
    assert backend.calls == by_arm[ARM_RULES_LLM].llm_invoices  # arm 2 made no call


def test_the_strong_arm_asks_the_model_only_what_the_rules_cannot_settle(
    dataset: Path, tmp_path: Path
) -> None:
    """Arm 5: arm 1's settled answers stand, whatever the model says about the rest."""
    backend = _Reckless()
    resolver = Resolver(
        CFG,
        ReplyCache(tmp_path),
        backend=backend,
        live=True,
        provider="claude",
        guard=fast_guard(CFG.resolver.providers["claude"].limits),
    )
    data = load_batch(dataset, 1)
    match = match_batch(data, CFG.matcher, load_state_codes())
    arms = model_arms(resolver)
    base = {d.invoice_id: d for d in rules_only(data, match, CFG).decisions}
    left = {i for i, d in base.items() if d.status is InvoiceStatus.UNRESOLVED}
    assert left  # otherwise this test shows nothing

    arms[ARM_VERIFIED](data, match, CFG)
    calls = backend.calls
    run = arms[ARM_STRONG](data, match, CFG)
    assert backend.calls == calls  # the same prompts as arm 4, so its saved replies are reused
    assert run.arm == ARM_STRONG
    assert {s.invoice_id for s in run.steps} == left and run.verified == len(left)
    got = {d.invoice_id: d for d in run.decisions}
    assert got.keys() == base.keys()
    assert all(got[i] == base[i] for i in base if i not in left)

    # No GSTR-2B row is used for two invoices.
    used = [r for d in run.decisions if d.status is InvoiceStatus.MATCHED for r in d.row_ids]
    assert len(used) == len(set(used))
