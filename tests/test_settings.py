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
    assert settings.generator.n_test_suppliers < settings.generator.n_suppliers
    assert settings.models.local_llm


def test_settings_are_read_only() -> None:
    with pytest.raises(ValidationError):
        load_settings().rules.amount_tolerance = 5  # type: ignore[misc]


@pytest.mark.parametrize(
    ("section", "key", "value"),
    [
        ("rules", "amount_tolrance", 1.0),  # typo → unknown key
        ("generator", "error_rate", 1.5),  # out of range
        ("generator", "end_date", "2024-01-01"),  # before start
        ("generator", "n_test_suppliers", 99),  # more than suppliers
        ("generator", "noise_weights", {"clean": 0, "mild": 0, "heavy": 0}),
        ("extraction", "min_field_confidence", -0.1),
    ],
)
def test_bad_settings_fail_loudly(section: str, key: str, value: Any) -> None:
    raw = _raw()
    raw[section][key] = value
    with pytest.raises(ValidationError):
        AppSettings.model_validate(raw)


def test_missing_section_fails(tmp_path: Path) -> None:
    raw = _raw()
    del raw["matching"]
    with pytest.raises(ValidationError):
        AppSettings.model_validate(raw)
