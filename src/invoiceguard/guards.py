"""Hard guards for the project's two non-negotiable rules.

1. Privacy: files under data/private/ never go to a cloud service.
2. Honesty: results aren't published while the GST config is unverified.

Both raise instead of warning, so a mistake stops the run.
"""

from pathlib import Path

import yaml

from invoiceguard.config import CONFIG_DIR, PROJECT_ROOT, RateTable

PRIVATE_DIR = PROJECT_ROOT / "data" / "private"
LOCAL_PROVIDERS = frozenset({"ollama"})


class PrivacyError(RuntimeError):
    """Raised when private data would be sent to a cloud provider."""


class UnverifiedConfigError(RuntimeError):
    """Raised when results would be published from unverified GST config."""


class RealRecordsError(RuntimeError):
    """Raised when a step that only makes sense on made-up data is asked to use real books."""


def is_private(path: Path, private_dir: Path | None = None) -> bool:
    return path.resolve().is_relative_to((private_dir or PRIVATE_DIR).resolve())


def assert_made_up(path: Path, step: str) -> None:
    """Call before inventing records or payments for the books in `path`."""
    if is_private(path):
        raise RealRecordsError(f"{path} holds real records, and {step}")


def assert_cloud_allowed(path: Path, provider: str, private_dir: Path | None = None) -> None:
    """Call before sending any file's content to `provider`."""
    if provider not in LOCAL_PROVIDERS and is_private(path, private_dir):
        raise PrivacyError(
            f"{path.name} is in data/private/ and may only be processed locally "
            f"(provider {provider!r} is a cloud service)"
        )


def unverified_config_problems(
    rates: RateTable, state_codes_path: Path = CONFIG_DIR / "state_codes.yaml"
) -> list[str]:
    problems = []
    unverified = rates.unverified_periods()
    if unverified:
        problems.append(
            f"hsn_rates.csv: {len(unverified)} rate period(s) not VERIFIED: {'; '.join(unverified)}"
        )
    with state_codes_path.open(encoding="utf-8") as f:
        meta = yaml.safe_load(f)
    if not meta.get("verified_on"):
        problems.append("state_codes.yaml: verified_on is empty")
    return problems


def require_verified_config(
    rates: RateTable, state_codes_path: Path = CONFIG_DIR / "state_codes.yaml"
) -> None:
    """Call before writing any result meant for the README or reports."""
    problems = unverified_config_problems(rates, state_codes_path)
    if problems:
        raise UnverifiedConfigError(
            "Verify the GST config against CBIC and the GST portal before publishing results:\n- "
            + "\n- ".join(problems)
        )
