"""Load the config files: state codes, the dated HSN/SAC rate table, settings."""

import csv
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import cache
from pathlib import Path

import yaml

from invoiceguard.settings import AppSettings

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = PROJECT_ROOT / "config"


@cache
def load_settings(path: Path = CONFIG_DIR / "settings.yaml") -> AppSettings:
    """Load and validate settings.yaml; raises on unknown keys or bad values."""
    with path.open(encoding="utf-8") as f:
        return AppSettings.model_validate(yaml.safe_load(f))


@cache
def load_state_names(path: Path = CONFIG_DIR / "state_codes.yaml") -> dict[str, str]:
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return {str(code): str(name) for code, name in data["codes"].items()}


def load_state_codes() -> frozenset[str]:
    return frozenset(load_state_names())


@dataclass(frozen=True)
class RateRow:
    hsn_sac: str
    description: str
    rate: Decimal
    effective_from: date
    effective_to: date | None
    status: str


class RateTable:
    """HSN/SAC → GST rate, looked up by the invoice date."""

    def __init__(self, rows: list[RateRow]) -> None:
        self._rows: dict[str, list[RateRow]] = {}
        for row in rows:
            self._rows.setdefault(row.hsn_sac, []).append(row)

    def row_for(self, hsn_sac: str, on: date) -> RateRow | None:
        """Return the row in force on `on`, or None if the code is unknown."""
        for row in self._rows.get(hsn_sac, []):
            if row.effective_from <= on and (row.effective_to is None or on <= row.effective_to):
                return row
        return None

    def rate_for(self, hsn_sac: str, on: date) -> Decimal | None:
        """Return the rate in force on `on`, or None if the code is unknown."""
        row = self.row_for(hsn_sac, on)
        return row.rate if row else None

    def verified_codes_on(self, on: date) -> list[str]:
        """Codes whose rate on `on` is VERIFIED (the generator uses only these)."""
        return [
            code
            for code in self.codes()
            if (row := self.row_for(code, on)) is not None and row.status == "VERIFIED"
        ]

    def codes(self) -> list[str]:
        return sorted(self._rows)

    def unverified_codes(self) -> list[str]:
        """Codes with at least one unverified period (conservative: any gap counts)."""
        return sorted(
            {r.hsn_sac for rows in self._rows.values() for r in rows if r.status != "VERIFIED"}
        )

    def unverified_periods(self) -> list[str]:
        """The exact unverified rows, e.g. '8415 from 2017-07-01 to 2025-09-21'."""
        return [
            f"{r.hsn_sac} from {r.effective_from} to {r.effective_to or 'now'}"
            for code in self.codes()
            for r in self._rows[code]
            if r.status != "VERIFIED"
        ]


@cache
def load_rate_table(path: Path = CONFIG_DIR / "hsn_rates.csv") -> RateTable:
    with path.open(encoding="utf-8", newline="") as f:
        rows = [
            RateRow(
                hsn_sac=r["hsn_sac"],
                description=r["description"],
                rate=Decimal(r["rate"]),
                effective_from=date.fromisoformat(r["effective_from"]),
                effective_to=date.fromisoformat(r["effective_to"]) if r["effective_to"] else None,
                status=r["status"],
            )
            for r in csv.DictReader(f)
        ]
    return RateTable(rows)
