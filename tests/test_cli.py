from pathlib import Path

import pytest
from typer.testing import CliRunner

from invoiceguard.cli import app

runner = CliRunner()


def test_help_lists_commands() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for command in ("doctor", "generate", "match", "evaluate", "pilot", "migrate"):
        assert command in result.output


def test_generate_writes_every_batch(tmp_path: Path) -> None:
    result = runner.invoke(app, ["generate", "--out", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "batch 3 (2026-06, held out)" in result.output
    assert (tmp_path / "manifest.json").exists()
    assert (tmp_path / "truth" / "batch_3_labels.csv").exists()


def test_match_counts_a_dev_batch_and_refuses_the_heldout_one(tmp_path: Path) -> None:
    assert runner.invoke(app, ["generate", "--out", str(tmp_path)]).exit_code == 0
    result = runner.invoke(app, ["match", "--data", str(tmp_path), "--batch", "1"])
    assert result.exit_code == 0, result.output
    assert "MATCHED" in result.output
    refused = runner.invoke(app, ["match", "--data", str(tmp_path), "--batch", "3"])
    assert refused.exit_code == 2
    assert "held out" in refused.output


def test_evaluate_writes_a_draft_report_and_refuses_the_heldout_batch(tmp_path: Path) -> None:
    data, out = tmp_path / "data", tmp_path / "report.md"
    result = runner.invoke(app, ["evaluate", "--data", str(data), "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert "Generated the dataset" in result.output
    assert "Draft: development batches 1, 2 only" in out.read_text(encoding="utf-8")
    refused = runner.invoke(app, ["evaluate", "--data", str(data), "--batches", "3"])
    assert refused.exit_code == 2


def test_pilot_estimates_cost_without_calling_the_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("the API client must not be built without --live")

    monkeypatch.setattr("invoiceguard.agent.backend.AnthropicBackend.__init__", no_network)
    assert runner.invoke(app, ["generate", "--out", str(tmp_path)]).exit_code == 0
    result = runner.invoke(app, ["pilot", "--data", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "Guess before spending" in result.output and "No API call made" in result.output
    held = runner.invoke(app, ["pilot", "--data", str(tmp_path), "--batch", "3"])
    assert held.exit_code == 2


def test_pilot_replay_uses_only_saved_replies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("a replay must not build an API client")

    monkeypatch.setattr("invoiceguard.agent.groq_backend.GroqBackend.__init__", no_network)
    data, cache = tmp_path / "data", tmp_path / "empty-cache"
    assert runner.invoke(app, ["generate", "--out", str(data)]).exit_code == 0
    args = ["pilot", "--data", str(data), "--replay", "--cache", str(cache)]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    assert "Stopped: no saved reply" in result.output
    assert "Verifier passed 0 of 0 replies" in result.output


def test_evaluate_reports_model_arms_not_run_without_saved_replies(tmp_path: Path) -> None:
    data, out = tmp_path / "data", tmp_path / "report.md"
    args = ["evaluate", "--data", str(data), "--out", str(out), "--cache", str(tmp_path / "c")]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    assert "llm_only: not run" in result.output and "rules_llm: not run" in result.output


def test_migrate_creates_the_database(tmp_path: Path) -> None:
    url = f"sqlite:///{(tmp_path / 'cli.db').as_posix()}"
    result = runner.invoke(app, ["migrate", "--db-url", url])
    assert result.exit_code == 0, result.output
    assert "up to date" in result.output
    assert (tmp_path / "cli.db").exists()


def test_doctor_reports_every_check() -> None:
    result = runner.invoke(app, ["doctor"])
    for name in ("Python", "settings.yaml", "GST config verified", "Disk space", "Ollama"):
        assert name in result.output


def test_a_failed_api_call_is_one_clear_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import anthropic
    import httpx2 as httpx

    def broke(self: object, request: object, raw: object) -> None:
        response = httpx.Response(400, request=httpx.Request("POST", "https://example.test"))
        raise anthropic.BadRequestError("credit balance is too low", response=response, body=None)

    monkeypatch.setattr("invoiceguard.agent.backend.AnthropicBackend.turn", broke)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-used")
    assert runner.invoke(app, ["generate", "--out", str(tmp_path)]).exit_code == 0
    args = ["pilot", "--data", str(tmp_path), "--live", "--provider", "claude"]
    args += ["--cache", str(tmp_path / "c")]
    result = runner.invoke(app, args)
    assert result.exit_code == 3
    assert "The API call failed: credit balance is too low" in result.output


def test_run_records_a_dev_batch_and_verifies_the_chain(tmp_path: Path) -> None:
    data, url = tmp_path / "data", f"sqlite:///{(tmp_path / 'run.db').as_posix()}"
    assert runner.invoke(app, ["generate", "--out", str(data)]).exit_code == 0
    args = ["run", "--batch", "1", "--arm", "rules_only", "--data", str(data), "--db-url", url]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    assert "200 invoices decided" in result.output
    assert "Bound violations: 0" in result.output
    assert "Wrote 402 audit events" in result.output
    assert "Queued 175 payouts for a person to approve" in result.output
    assert "Audit chain verified: 402 events" in result.output


def test_run_refuses_the_heldout_batch_before_reading_it(tmp_path: Path) -> None:
    # No dataset exists at all: the refusal comes before any file is opened.
    url = f"sqlite:///{(tmp_path / 'run.db').as_posix()}"
    args = ["run", "--batch", "3", "--data", str(tmp_path / "none"), "--db-url", url]
    result = runner.invoke(app, args)
    assert result.exit_code == 2
    assert "held out" in result.output
    assert not (tmp_path / "run.db").exists()


def test_run_without_saved_replies_writes_nothing(tmp_path: Path) -> None:
    data, db = tmp_path / "data", tmp_path / "run.db"
    assert runner.invoke(app, ["generate", "--out", str(data)]).exit_code == 0
    args = ["run", "--batch", "1", "--data", str(data), "--db-url", f"sqlite:///{db.as_posix()}"]
    result = runner.invoke(app, [*args, "--cache", str(tmp_path / "empty")])
    assert result.exit_code == 2
    assert "Nothing was written" in result.output
    unknown = runner.invoke(app, [*args, "--arm", "nope"])
    assert unknown.exit_code == 2 and "unknown arm" in unknown.output


def test_pay_pays_nothing_until_a_person_approves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data, url = tmp_path / "data", f"sqlite:///{(tmp_path / 'pay.db').as_posix()}"
    assert runner.invoke(app, ["generate", "--out", str(data)]).exit_code == 0
    run = ["run", "--batch", "1", "--arm", "rules_only", "--data", str(data), "--db-url", url]
    assert runner.invoke(app, run).exit_code == 0
    pay = ["pay", "--batch", "1", "--data", str(data), "--db-url", url]
    result = runner.invoke(app, pay)
    assert result.exit_code == 0, result.output
    assert "0 approved payouts" in result.output and "Audit chain verified" in result.output

    held = runner.invoke(app, ["pay", "--batch", "3", "--db-url", url])
    assert held.exit_code == 2 and "held out" in held.output
    for name in ("RAZORPAYX_KEY_ID", "RAZORPAYX_KEY_SECRET", "RAZORPAYX_ACCOUNT_NUMBER"):
        monkeypatch.setenv(name, "")
    no_keys = runner.invoke(app, [*pay, "--gateway", "razorpayx-test"])
    assert no_keys.exit_code == 2 and "Nothing was paid" in no_keys.output
    unknown = runner.invoke(app, [*pay, "--gateway", "bank"])
    assert unknown.exit_code == 2 and "unknown gateway" in unknown.output


def test_the_demo_can_be_prepared_once_and_reused(tmp_path: Path) -> None:
    out = tmp_path / "demo"
    args = ["demo", "--data", str(tmp_path / "data"), "--prepare", str(out)]
    result = CliRunner().invoke(app, args)
    assert result.exit_code == 0, result.output
    assert (out / "seed.db").exists()
    kept = {p.name for p in (out / "records").iterdir()}
    assert kept == {"batch_1", "batch_101", "buyer.json", "vendors.csv"}  # no held-out batch
