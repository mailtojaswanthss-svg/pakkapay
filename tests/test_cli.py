import json
from pathlib import Path

from typer.testing import CliRunner

from invoiceguard.cli import app

runner = CliRunner()


def test_help_lists_commands() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for command in ("doctor", "generate", "migrate", "load-db"):
        assert command in result.output


def test_generate_migrate_and_load(tmp_path: Path) -> None:
    data = tmp_path / "data"
    result = runner.invoke(
        app, ["generate", "--out", str(data), "--n-invoices", "30", "--no-render"]
    )
    assert result.exit_code == 0, result.output
    counts = json.loads(result.output[: result.output.rindex("}") + 1])
    assert counts["invoices"] >= 30
    assert "UNVERIFIED" in result.output

    url = f"sqlite:///{(tmp_path / 'cli.db').as_posix()}"
    assert runner.invoke(app, ["migrate", "--db-url", url]).exit_code == 0
    loaded = runner.invoke(app, ["load-db", "--data", str(data), "--db-url", url])
    assert loaded.exit_code == 0, loaded.output
    loaded_json = loaded.output[loaded.output.index("{") : loaded.output.rindex("}") + 1]
    assert json.loads(loaded_json)["invoices"] == counts["invoices"]


def test_doctor_quick_reports_every_check() -> None:
    result = runner.invoke(app, ["doctor", "--quick"])
    for name in ("Python", "settings.yaml", "GST config verified", "Disk space", "Ollama"):
        assert name in result.output
