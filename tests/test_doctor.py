import pytest

from invoiceguard.doctor import (
    check_disk,
    check_env,
    check_gst_config,
    check_ollama,
    check_python,
    check_settings,
)
from invoiceguard.settings import EnvSettings


def _env(**values: str) -> EnvSettings:
    return EnvSettings(_env_file=None, **values)  # type: ignore[call-arg, arg-type]


def test_basic_checks_pass() -> None:
    assert check_python().status == "ok"
    assert check_settings().status == "ok"
    assert check_disk().status in {"ok", "warn"}


def test_unverified_gst_config_is_a_warning() -> None:
    result = check_gst_config()
    assert result.status == "warn"
    assert "UNVERIFIED" in result.detail


def test_local_mode_is_ok() -> None:
    assert check_env(_env(llm_provider="ollama")).status == "ok"


def test_cloud_mode_without_key_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert check_env(_env(llm_provider="claude")).status == "fail"


def test_cloud_mode_with_key_warns() -> None:
    result = check_env(_env(llm_provider="claude", anthropic_api_key="test-key"))
    assert result.status == "warn"
    assert "synthetic data only" in result.detail


def test_unreachable_ollama_is_only_a_warning() -> None:
    # Ollama is an optional offline fallback in v2, so it can't block the project.
    assert check_ollama(_env(ollama_host="http://127.0.0.1:9")).status == "warn"
