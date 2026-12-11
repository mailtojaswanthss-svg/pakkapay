"""Typed, validated settings.

- `AppSettings` mirrors config/settings.yaml. Unknown keys and out-of-range
  values fail at startup instead of silently using a wrong number.
- `EnvSettings` reads secrets and machine-specific paths from the environment
  or .env (never committed).
"""

from datetime import date
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Share = float  # documented alias; ranges are enforced per field below
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"  # found from any working directory


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RulesSettings(_Strict):
    amount_tolerance: float = Field(ge=0)
    round_off_max: float = Field(ge=0, le=1)
    invoice_number_max_length: int = Field(gt=0)
    duplicate_window_days: int = Field(ge=0)


class MatchingSettings(_Strict):
    po_price_tolerance_pct: float = Field(ge=0, le=100)
    po_quantity_tolerance_pct: float = Field(ge=0, le=100)
    payment_amount_tolerance: float = Field(ge=0)
    payment_days_before: int = Field(ge=0)
    payment_days_after: int = Field(ge=0)
    payment_near_amount_pct: float = Field(ge=0, le=100)
    price_anomaly_ratio: float = Field(gt=1)
    price_history_min: int = Field(ge=1)


class RiskSettings(_Strict):
    approval_limit: int = Field(gt=0)


class ApiSettings(_Strict):
    reference_data: str = Field(min_length=1)  # relative to the project folder
    upload_dir: str = Field(min_length=1)
    max_upload_mb: int = Field(gt=0, le=50)
    second_reading: bool


class ExtractionSettings(_Strict):
    min_field_confidence: float = Field(ge=0, le=1)


class ModelSettings(_Strict):
    local_llm: str = Field(min_length=1)
    local_llm_small: str = Field(min_length=1)
    layout_ocr: str = Field(min_length=1)


class GeneratorSettings(_Strict):
    seed: int
    start_date: date
    end_date: date
    n_suppliers: int = Field(gt=0)
    n_test_suppliers: int = Field(ge=0)
    n_invoices: int = Field(gt=0)
    error_rate: Share = Field(ge=0, le=1)
    two_error_share: Share = Field(ge=0, le=1)
    soft_share: Share = Field(ge=0, le=1)
    heldout_error_types: list[str]
    n_layouts: int = Field(gt=0)
    n_heldout_layouts: int = Field(ge=0)
    pdf_share: Share = Field(ge=0, le=1)
    noise_weights: dict[Literal["clean", "mild", "heavy"], float]
    approval_limit: int = Field(gt=0)
    payment_probability: Share = Field(ge=0, le=1)
    supplier_states: list[str] = Field(min_length=2)
    val_share: Share = Field(ge=0, le=1)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.end_date <= self.start_date:
            raise ValueError("end_date must be after start_date")
        if self.n_test_suppliers >= self.n_suppliers:
            raise ValueError("n_test_suppliers must be smaller than n_suppliers")
        if self.n_heldout_layouts >= self.n_layouts:
            raise ValueError("n_heldout_layouts must be smaller than n_layouts")
        if self.n_heldout_layouts > self.n_test_suppliers:
            raise ValueError("each held-out layout needs its own test supplier")
        if any(w < 0 for w in self.noise_weights.values()) or sum(self.noise_weights.values()) == 0:
            raise ValueError("noise_weights must be non-negative and not all zero")
        return self


class AppSettings(_Strict):
    rules: RulesSettings
    matching: MatchingSettings
    risk: RiskSettings
    extraction: ExtractionSettings
    api: ApiSettings
    models: ModelSettings
    generator: GeneratorSettings


class EnvSettings(BaseSettings):
    """Secrets and machine-specific values from environment variables or .env."""

    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")

    llm_provider: Literal["ollama", "groq", "claude"] = "ollama"
    groq_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    database_url: str = "sqlite:///invoiceguard.db"
    tesseract_cmd: str | None = None
    ollama_host: str = "http://127.0.0.1:11434"

    @property
    def is_local_only(self) -> bool:
        """True when no data leaves the machine (PLAN_v1.md, privacy modes)."""
        return self.llm_provider == "ollama"
