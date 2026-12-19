"""Phase 7: one batch end to end, with its whole audit trail (dev batches only)."""

from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import pytest
from builders import fast_guard
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from test_evaluation import _Reckless

from invoiceguard.agent.cache import ReplyCache
from invoiceguard.agent.resolver import Resolver
from invoiceguard.config import load_rate_table, load_settings
from invoiceguard.data_gen.files import load_batch
from invoiceguard.data_gen.generate import generate_dataset
from invoiceguard.db.audit import verify_chain
from invoiceguard.db.events import invoice_history
from invoiceguard.db.models import AuditEvent
from invoiceguard.db.session import init_db, make_engine, make_session_factory
from invoiceguard.evaluation.arms import ARM_RULES_ONLY, rules_only
from invoiceguard.evaluation.model_arms import ARM_RULES_LLM, ARM_VERIFIED, model_arms
from invoiceguard.evaluation.run import HeldOutRefused
from invoiceguard.pipeline import run_batch

CFG = load_settings()


@pytest.fixture(scope="module")
def dataset(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("dataset")
    generate_dataset(CFG.data_gen, load_rate_table(), out)
    return out


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    e = make_engine(f"sqlite:///{(tmp_path / 'run.db').as_posix()}")
    init_db(e)
    yield e
    e.dispose()


def _actions(factory: sessionmaker[Session]) -> Counter[str]:
    with factory() as s:
        return Counter(s.scalars(select(AuditEvent.action)))


def test_a_rules_only_batch_is_recorded_and_verifies(dataset: Path, engine: Engine) -> None:
    factory = make_session_factory(engine)
    done = run_batch(factory, load_batch(dataset, 1), CFG, ARM_RULES_ONLY, rules_only)
    n = len(done.run.decisions)
    assert n == 200 and done.run.bound_violations == ()
    assert done.events == 2 * n + 2  # start, matched + decided per invoice, finish
    assert done.chain.ok and done.chain.checked == done.events
    counts = _actions(factory)
    assert counts == {"batch_started": 1, "matched": n, "decided": n, "batch_finished": 1}

    # Each invoice's trail says why its money moved, and matches the decision.
    d = done.run.decisions[0]
    with factory() as s:
        trail = invoice_history(s, d.invoice_id)
        assert [e.action for e in trail] == ["matched", "decided"]
        out = trail[-1].outputs
        assert (out["action"], out["release_paise"], out["hold_paise"]) == (
            d.action.value,
            d.release_paise,
            d.hold_paise,
        )
        finished = s.scalars(select(AuditEvent).where(AuditEvent.action == "batch_finished")).one()
    assert finished.outputs["release_paise"] == sum(x.release_paise for x in done.run.decisions)
    assert finished.outputs["bound_violations"] == []


def test_a_second_batch_extends_the_same_chain(dataset: Path, engine: Engine) -> None:
    factory = make_session_factory(engine)
    first = run_batch(factory, load_batch(dataset, 1), CFG, ARM_RULES_ONLY, rules_only)
    second = run_batch(factory, load_batch(dataset, 2), CFG, ARM_RULES_ONLY, rules_only)
    assert second.chain.ok and second.chain.checked == first.events + second.events


def test_the_heldout_batch_is_refused_and_nothing_is_written(dataset: Path, engine: Engine) -> None:
    factory = make_session_factory(engine)
    heldout = load_batch(dataset, CFG.data_gen.heldout_batch)
    with pytest.raises(HeldOutRefused):
        run_batch(factory, heldout, CFG, ARM_RULES_ONLY, rules_only)
    with factory() as s:
        assert s.scalar(select(func.count()).select_from(AuditEvent)) == 0


def _reckless(tmp_path: Path) -> Resolver:
    return Resolver(
        CFG,
        ReplyCache(tmp_path / "cache"),
        backend=_Reckless(),
        live=True,
        provider="claude",
        guard=fast_guard(CFG.resolver.providers["claude"].limits),
    )


def test_the_model_arm_records_each_proposal_and_its_check(
    dataset: Path, engine: Engine, tmp_path: Path
) -> None:
    factory = make_session_factory(engine)
    arm = model_arms(_reckless(tmp_path))[ARM_VERIFIED]
    done = run_batch(factory, load_batch(dataset, 1), CFG, ARM_VERIFIED, arm)
    assert done.chain.ok
    steps = len(done.run.steps)
    assert steps > 0
    counts = _actions(factory)
    assert counts["resolver_proposed"] == counts["verified"] == steps
    assert done.events == 2 * len(done.run.decisions) + 2 + 2 * steps

    # The reckless model's "MATCHED" never survives: every check failed and it escalated.
    step = done.run.steps[0]
    with factory() as s:
        trail = invoice_history(s, step.invoice_id)
        assert [e.action for e in trail] == ["matched", "resolver_proposed", "verified", "decided"]
        proposed, verified, decided = (e.outputs for e in trail[1:])
    assert proposed["raw_output"] and proposed["prompt_hash"] and trail[1].actor == "agent"
    assert verified["passed"] is False
    assert decided["action"] == "ESCALATE"
    with factory() as s:
        assert verify_chain(s).ok


def test_arm_3_records_proposals_with_no_verifier_event(
    dataset: Path, engine: Engine, tmp_path: Path
) -> None:
    factory = make_session_factory(engine)
    arm = model_arms(_reckless(tmp_path))[ARM_RULES_LLM]
    done = run_batch(factory, load_batch(dataset, 1), CFG, ARM_RULES_LLM, arm)
    counts = _actions(factory)
    assert done.chain.ok and counts["resolver_proposed"] == len(done.run.steps) > 0
    assert counts["verified"] == 0
