from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from invoiceguard.config import RateRow, RateTable, load_rate_table
from invoiceguard.guards import (
    PRIVATE_DIR,
    PrivacyError,
    UnverifiedConfigError,
    assert_cloud_allowed,
    is_private,
    require_verified_config,
    unverified_config_problems,
)
from invoiceguard.settings import EnvSettings

PROJECT_ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("provider", ["claude", "any-other-cloud"])
def test_private_files_never_go_to_cloud(provider: str) -> None:
    with pytest.raises(PrivacyError):
        assert_cloud_allowed(PRIVATE_DIR / "my_invoice.pdf", provider)


def test_private_files_can_be_processed_locally() -> None:
    assert_cloud_allowed(PRIVATE_DIR / "my_invoice.pdf", "ollama")


def test_synthetic_files_may_use_cloud() -> None:
    assert_cloud_allowed(PROJECT_ROOT / "data" / "synthetic" / "x.pdf", "claude")


def test_path_tricks_do_not_escape_the_check() -> None:
    sneaky = PROJECT_ROOT / "data" / "synthetic" / ".." / "private" / "x.pdf"
    assert is_private(sneaky)


def test_private_folder_is_gitignored() -> None:
    # v2 has no container yet; when one is added, its .dockerignore must exclude data/private.
    assert "data/private/*" in (PROJECT_ROOT / ".gitignore").read_text(encoding="utf-8")


def test_current_config_is_flagged_unverified() -> None:
    problems = unverified_config_problems(load_rate_table())
    assert any("hsn_rates.csv" in p for p in problems)
    with pytest.raises(UnverifiedConfigError):
        require_verified_config(load_rate_table())


def test_verified_config_passes(tmp_path: Path) -> None:
    states = tmp_path / "state_codes.yaml"
    states.write_text("verified_on: 2026-11-05\ncodes: {'33': Tamil Nadu}\n", encoding="utf-8")
    rates = RateTable(
        [RateRow("8471", "Computers", Decimal(18), date(2017, 7, 1), None, "VERIFIED")]
    )
    require_verified_config(rates, states)


def test_local_only_mode_is_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    env = EnvSettings(_env_file=None)  # type: ignore[call-arg]
    assert env.llm_provider == "ollama"
    assert env.is_local_only
