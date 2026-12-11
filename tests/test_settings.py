from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from invoiceguard.config import CONFIG_DIR, load_settings
from invoiceguard.settings import AppSettings


def _raw() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(
        (CONFIG_DIR / "settings.yaml").read_text(encoding="utf-8")
    )
    return data


def test_shipped_settings_are_valid() -> None:
    settings = load_settings()
    assert settings.models.local_llm
    assert settings.models.local_llm_small


def test_settings_are_read_only() -> None:
    with pytest.raises(ValidationError):
        load_settings().models.local_llm = "other"  # type: ignore[misc]


@pytest.mark.parametrize(
    ("section", "key", "value"),
    [
        ("models", "local_lm", "qwen3.5:9b"),  # typo → unknown key
        ("models", "local_llm", ""),  # empty model tag
    ],
)
def test_bad_settings_fail_loudly(section: str, key: str, value: Any) -> None:
    raw = _raw()
    raw[section][key] = value
    with pytest.raises(ValidationError):
        AppSettings.model_validate(raw)


def test_missing_section_fails(tmp_path: Path) -> None:
    raw = _raw()
    del raw["models"]
    with pytest.raises(ValidationError):
        AppSettings.model_validate(raw)
