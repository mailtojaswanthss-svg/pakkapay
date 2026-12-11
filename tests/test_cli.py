from pathlib import Path

from typer.testing import CliRunner

from invoiceguard.cli import app

runner = CliRunner()


def test_help_lists_commands() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for command in ("doctor", "generate", "migrate"):
        assert command in result.output


def test_generate_writes_every_batch(tmp_path: Path) -> None:
    result = runner.invoke(app, ["generate", "--out", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "batch 3 (2026-06, held out)" in result.output
    assert (tmp_path / "manifest.json").exists()
    assert (tmp_path / "truth" / "batch_3_labels.csv").exists()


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
