"""Phase 10: the handled-failure demo and 100 seeded runs that crash at random points.

The bar (PLAN.md, 4.10): zero double payments, zero overpayments, and the
audit chain verifies after every run. Dev batch 1 only.
"""

import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest
from typer.testing import CliRunner

from invoiceguard.cli import app
from invoiceguard.config import load_rate_table, load_settings
from invoiceguard.data_gen.files import BatchData, load_batch
from invoiceguard.data_gen.generate import generate_dataset
from invoiceguard.db.models import LedgerPayout
from invoiceguard.payouts import demo

CFG = load_settings()
APPROVE, RUNS = 20, 100


@pytest.fixture(scope="module")
def dataset(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("dataset")
    generate_dataset(CFG.data_gen, load_rate_table(), out)
    return out


@pytest.fixture(scope="module")
def data(dataset: Path) -> BatchData:
    return load_batch(dataset, 1)


@pytest.fixture(scope="module")
def result(data: BatchData, tmp_path_factory: pytest.TempPathFactory) -> demo.DemoResult:
    work = tmp_path_factory.mktemp("demo")
    return demo.run_demo(work, data, CFG, approve=APPROVE, runs=RUNS)


def test_the_three_scenarios_pass(result: demo.DemoResult) -> None:
    assert result.approved == APPROVE
    assert [s.passed for s in result.scenarios] == [True, True, True], [
        s.story for s in result.scenarios
    ]
    outage, lost, kill = result.scenarios
    assert any("payout_failed" in line for line in outage.story)  # the log shows where
    assert outage.checks[-1].ledger_payouts == APPROVE
    assert lost.checks[-1].ledger_payouts == APPROVE
    assert kill.checks[-1].ledger_payouts == demo.SCENARIO_AT["kill"]


def test_100_random_crashes_never_pay_twice_or_too_much(result: demo.DemoResult) -> None:
    runs = result.chaos
    assert len(runs) == RUNS
    assert sum(r.final.double_paid for r in runs) == 0
    assert sum(r.final.overpaid for r in runs) == 0
    assert all(r.safe_every_time for r in runs)  # including the chain, after every attempt
    assert all(r.final.chain_ok for r in runs)
    assert all(r.final.paid_paise <= r.final.approved_paise for r in runs)
    assert all(r.finished for r in runs)
    for r in runs:
        if not r.killed:  # without a kill, everything approved is paid exactly once
            assert r.final.ledger_payouts == APPROVE
            assert r.final.paid_paise == r.final.approved_paise


def test_every_kind_of_failure_actually_fired(result: demo.DemoResult) -> None:
    fired = [f.split("@")[0] for r in result.chaos for f in r.faults]
    assert {kind: fired.count(kind) > 0 for kind in demo.FAULT_KINDS} == dict.fromkeys(
        demo.FAULT_KINDS, True
    )
    killed = [r for r in result.chaos if r.killed]
    # Nothing paid after a kill is checked after every attempt (safe_every_time);
    # call numbers restart each attempt, so the kill's call number is no payout count.
    assert killed and all(r.safe_every_time for r in killed)


def test_the_report_states_the_result(result: demo.DemoResult) -> None:
    text = demo.report(result)
    assert "**Result: PASSED.**" in text
    assert "| Invoices paid twice (all runs) | 0 |" in text
    assert f"| Runs | {RUNS} |" in text
    assert "Demo, not tax advice" in text


def test_the_checker_catches_a_double_payment(
    data: BatchData, result: demo.DemoResult, tmp_path: Path
) -> None:
    """So a clean result means something: plant the faults the checker must see."""
    db = tmp_path / "planted.db"
    shutil.copyfile(next(Path(p) for p in _scenario_dbs(result, tmp_path)), db)
    factory = demo.open_db(db)
    with factory() as s:
        row = s.query(LedgerPayout).first()
        assert row is not None
        twin = LedgerPayout(
            idempotency_key="z" * 32,
            gateway_ref="sim_pout_twin",
            batch=row.batch,
            invoice_id=row.invoice_id,
            vendor_id=row.vendor_id,
            amount_paise=row.amount_paise + 1,
            status="processed",
            body_hash="0" * 64,
            created_at=datetime.now(UTC).isoformat(),
        )
        s.add(twin)
        s.commit()
    found = demo.check(factory)
    assert found.double_paid == 1 and found.overpaid == 1 and not found.safe
    factory.kw["bind"].dispose()


def _scenario_dbs(result: demo.DemoResult, tmp_path: Path) -> list[Path]:
    # The outage scenario's database ends fully paid; find it next to the template.
    found = sorted(tmp_path.parent.glob("demo*/scenario_outage.db"))
    assert found, "the demo's scenario databases should exist"
    return found


def test_demo_failure_command_writes_its_report(dataset: Path, tmp_path: Path) -> None:
    out = tmp_path / "failure_demo.md"
    args = ["demo-failure", "--data", str(dataset), "--runs", "3", "--approve", "8"]
    result = CliRunner().invoke(app, [*args, "--work", str(tmp_path / "w"), "--report", str(out)])
    assert result.exit_code == 0, result.output
    assert "3 random-crash runs: double payments 0, overpayments 0" in result.output
    assert out.read_text(encoding="utf-8").startswith("# Handled-failure demo")
    held = CliRunner().invoke(app, ["demo-failure", "--batch", "3"])
    assert held.exit_code == 2 and "held out" in held.output


def test_the_demo_needs_payouts_left_after_each_scenario(data: BatchData, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="approve more than"):
        demo.run_demo(tmp_path, data, CFG, approve=demo.MIN_APPROVED, runs=0)
