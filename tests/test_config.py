from datetime import date
from decimal import Decimal

from invoiceguard.config import load_rate_table, load_settings, load_state_names


def test_state_codes_include_common_states() -> None:
    names = load_state_names()
    assert names["33"] == "Tamil Nadu"
    assert names["29"] == "Karnataka"
    assert all(len(code) == 2 for code in names)


def test_rate_lookup_uses_the_invoice_date() -> None:
    table = load_rate_table()
    assert table.rate_for("8415", date(2025, 9, 21)) == Decimal("28")
    assert table.rate_for("8415", date(2025, 9, 22)) == Decimal("18")
    assert table.rate_for("8471", date(2026, 1, 1)) == Decimal("18")


def test_unknown_code_returns_none() -> None:
    assert load_rate_table().rate_for("0000", date(2026, 1, 1)) is None


def test_rate_rows_never_overlap() -> None:
    table = load_rate_table()
    for code in table.codes():
        rows = sorted(table._rows[code], key=lambda r: r.effective_from)
        for earlier, later in zip(rows, rows[1:], strict=False):
            assert earlier.effective_to is not None
            assert earlier.effective_to < later.effective_from


def test_supplier_states_exist() -> None:
    names = load_state_names()
    assert all(code in names for code in load_settings()["generator"]["supplier_states"])
