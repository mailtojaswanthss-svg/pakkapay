"""Typed, validated settings.

- `AppSettings` mirrors config/settings.yaml. Unknown keys and out-of-range
  values fail at startup instead of silently using a wrong number.
- `EnvSettings` reads secrets and machine-specific paths from the environment
  or .env (never committed).
"""

import re
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"  # found from any working directory


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ModelSettings(_Strict):
    local_llm: str = Field(min_length=1)
    local_llm_small: str = Field(min_length=1)


PERIOD_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])$"
SHARE_TOLERANCE = 1e-9


class DataGenSettings(_Strict):
    """The synthetic dataset (PLAN.md, Part 4.2). Amounts are in rupees."""

    seed: int
    n_vendors: int = Field(ge=5)
    buyer_state: str = Field(pattern=r"^\d{2}$")
    other_states: list[str] = Field(min_length=1)
    intra_state_share: float = Field(ge=0, le=1)
    periods: list[str] = Field(min_length=2)  # one batch per GSTR-2B period
    heldout_batch: int = Field(ge=2)  # needs an earlier batch for re-entered duplicates
    invoices_per_batch: int = Field(ge=50)
    case_shares: dict[str, float]  # keys are the case names in data_gen/truth.py
    unseen_share: float = Field(ge=0, le=1)  # share of each case using unseen forms (held-out)
    taxable_buckets: list[tuple[int, int, float]] = Field(min_length=1)  # (min, max, weight)
    rounding_gap_max: int = Field(ge=1)
    tax_mismatch_min_taxable: int = Field(gt=0)
    tax_short_min: int = Field(gt=0)
    tax_short_max: int = Field(gt=0)
    split_min_taxable: int = Field(gt=0)
    non_3b_vendors_per_batch: int = Field(ge=2)
    gstr2b_only_rows: int = Field(ge=0)
    fixed_price_vendors: int = Field(ge=0)  # vendors on a fixed-price supply contract
    fixed_price_share: float = Field(ge=0, le=1)  # share of invoices that go to them
    gstr2b_only_fixed_price: int = Field(ge=0)  # 2B-only rows at a contract price
    prior_payout_share: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if any(not re.match(PERIOD_PATTERN, p) for p in self.periods):
            raise ValueError("periods must look like YYYY-MM")
        if self.periods != sorted(set(self.periods)):
            raise ValueError("periods must be distinct and in order")
        if self.heldout_batch > len(self.periods):
            raise ValueError("heldout_batch must be one of the periods")
        if any(s < 0 for s in self.case_shares.values()):
            raise ValueError("case_shares must be non-negative")
        if abs(sum(self.case_shares.values()) - 1) > SHARE_TOLERANCE:
            raise ValueError("case_shares must add up to 1")
        if self.tax_short_min > self.tax_short_max:
            raise ValueError("tax_short_min must not exceed tax_short_max")
        if self.tax_short_min <= self.rounding_gap_max:
            raise ValueError("a tax shortfall must be bigger than a rounding gap")
        if any(lo > hi or w <= 0 for lo, hi, w in self.taxable_buckets):
            raise ValueError("each taxable bucket needs min <= max and a positive weight")
        if self.non_3b_vendors_per_batch >= self.n_vendors:
            raise ValueError("non_3b_vendors_per_batch must leave other vendors")
        if self.fixed_price_vendors >= self.n_vendors:
            raise ValueError("fixed_price_vendors must leave other vendors")
        if self.gstr2b_only_fixed_price > self.gstr2b_only_rows:
            raise ValueError("gstr2b_only_fixed_price is part of gstr2b_only_rows")
        if self.gstr2b_only_fixed_price and not self.fixed_price_vendors:
            raise ValueError("gstr2b_only_fixed_price needs fixed_price_vendors")
        return self


class MatcherSettings(_Strict):
    """The deterministic matcher (PLAN.md, Part 4.3). Amounts are in rupees."""

    amount_tolerance: int = Field(ge=0)  # largest taxable or tax gap still called a match
    date_tolerance_days: int = Field(ge=0)  # largest invoice-date gap still called a match
    top_k_candidates: int = Field(ge=1)  # rows handed to the resolver per unresolved invoice


class EvaluationSettings(_Strict):
    """The evaluation harness and the rules-only baseline (PLAN.md, Part 6). Rupees."""

    decision_tolerance: int = Field(ge=0)  # an amount within this of the right one counts
    typo_min_similarity: float = Field(ge=0, le=1)  # baseline: accept a lone same-amount row
    typo_max_date_gap_days: int = Field(ge=0)  # ... only if its date is this close


class UsageLimits(_Strict):
    """Hard limits on live model calls (agent/limits.py). Per run unless it says per minute."""

    max_requests: int = Field(ge=1)
    max_tokens: int = Field(ge=1)  # input + output
    max_cost_usd: float = Field(ge=0)
    requests_per_minute: int = Field(ge=1)
    tokens_per_minute: int = Field(ge=0)  # 0: no pacing by tokens


class ProviderSettings(_Strict):
    model: str = Field(min_length=1)  # the default model
    allowed_models: list[str] = Field(min_length=1)  # any other model is refused
    limits: UsageLimits

    @model_validator(mode="after")
    def _allowed(self) -> Self:
        if self.model not in self.allowed_models:
            raise ValueError(f"model {self.model!r} is not in allowed_models")
        return self


Provider = Literal["claude", "groq"]


class ResolverSettings(_Strict):
    """The LLM resolver (PLAN.md, Part 4.4). Prices are US dollars per million tokens."""

    provider: Provider  # the default; --provider overrides it
    providers: dict[Provider, ProviderSettings]
    effort: Literal["low", "medium", "high"]  # Claude only
    max_tokens: int = Field(ge=1024)
    max_turns: int = Field(ge=2)  # a tool turn and an answer, at least
    pilot_invoices: int = Field(ge=2)
    prices_usd_per_mtok: dict[str, tuple[float, float]]  # model -> (input, output)
    estimate_output_tokens: int = Field(ge=1)  # per invoice, for the pre-spend estimate only

    @model_validator(mode="after")
    def _priced(self) -> Self:
        if self.provider not in self.providers:
            raise ValueError(f"resolver.provider {self.provider!r} has no settings")
        for name, p in self.providers.items():
            unpriced = [m for m in p.allowed_models if m not in self.prices_usd_per_mtok]
            if unpriced:
                raise ValueError(f"{name}: model {unpriced[0]!r} has no price")
        if any(i < 0 or o < 0 for i, o in self.prices_usd_per_mtok.values()):
            raise ValueError("prices must be non-negative")
        return self

    @property
    def model(self) -> str:
        return self.providers[self.provider].model


class VerifierSettings(_Strict):
    """The verifier (PLAN.md, Part 4.5)."""

    # Provisional: PLAN.md says the threshold is set on batch 2 only, and batch 2
    # has no saved model replies yet. Re-set it from batch 2's calibration table.
    min_confidence: float = Field(ge=0, le=1)
    # NOT_IN_2B is refused when an unclaimed row shown has the same amounts and a number
    # this alike (a likely typo). Same value as the baseline's typo rule, set on batches 1-2.
    lookalike_min_similarity: float = Field(ge=0, le=1)


class PolicySettings(_Strict):
    """The payout policy's hard bounds (PLAN.md, Part 5). Amounts are in rupees."""

    per_vendor_release_cap: int = Field(ge=0)  # B3: most released to one vendor in a batch
    per_batch_release_cap: int = Field(ge=0)  # B4: most released in one batch
    second_approval_above: int = Field(ge=0)  # B11: a larger release needs two people
    hold_review_days: int = Field(ge=1, le=180)  # B10: a hold is reviewed by invoice date + this


class PayoutSettings(_Strict):
    """How approved payouts are sent (PLAN.md, 4.9). Only RazorpayX test mode is ever used."""

    razorpayx_mode: Literal["NEFT", "RTGS", "IMPS"]
    razorpayx_purpose: str = Field(min_length=1)  # one of RazorpayX's purposes
    razorpayx_narration: str = Field(max_length=30, pattern=r"^[A-Za-z0-9 ]+$")
    fund_accounts: dict[str, str]  # vendor id -> RazorpayX test fund account id (fa_...)


class AppSettings(_Strict):
    # v2 modules add their own sections (matcher, policy, ...) as they are built.
    models: ModelSettings
    data_gen: DataGenSettings
    matcher: MatcherSettings
    evaluation: EvaluationSettings
    resolver: ResolverSettings
    verifier: VerifierSettings
    policy: PolicySettings
    payouts: PayoutSettings


class EnvSettings(BaseSettings):
    """Secrets and machine-specific values from environment variables or .env."""

    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")

    llm_provider: Literal["ollama", "claude"] = "ollama"
    anthropic_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    razorpayx_key_id: SecretStr | None = None  # test-mode keys only (rzp_test_...)
    razorpayx_key_secret: SecretStr | None = None
    razorpayx_account_number: str | None = None  # the test-mode debit account
    razorpayx_webhook_secret: SecretStr | None = None  # set when creating the webhook
    database_url: str = "sqlite:///invoiceguard.db"
    cookie_secure: bool = False  # true when served over https (the Docker image sets it)
    ollama_host: str = "http://127.0.0.1:11434"

    @property
    def is_local_only(self) -> bool:
        """True when no data leaves the machine (PLAN_v1.md, privacy modes)."""
        return self.llm_provider == "ollama"
