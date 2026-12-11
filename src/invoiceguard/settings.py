"""Typed, validated settings.

- `AppSettings` mirrors config/settings.yaml. Unknown keys and out-of-range
  values fail at startup instead of silently using a wrong number.
- `EnvSettings` reads secrets and machine-specific paths from the environment
  or .env (never committed).
"""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"  # found from any working directory


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ModelSettings(_Strict):
    local_llm: str = Field(min_length=1)
    local_llm_small: str = Field(min_length=1)


class AppSettings(_Strict):
    # v2 modules add their own sections (data_gen, matcher, policy, ...) as they are built.
    models: ModelSettings


class EnvSettings(BaseSettings):
    """Secrets and machine-specific values from environment variables or .env."""

    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")

    llm_provider: Literal["ollama", "claude"] = "ollama"
    anthropic_api_key: SecretStr | None = None
    database_url: str = "sqlite:///invoiceguard.db"
    ollama_host: str = "http://127.0.0.1:11434"

    @property
    def is_local_only(self) -> bool:
        """True when no data leaves the machine (PLAN_v1.md, privacy modes)."""
        return self.llm_provider == "ollama"
