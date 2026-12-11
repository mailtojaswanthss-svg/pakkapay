from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from invoiceguard.domain import format_rupees, percent_of, rupees, tax_split

RATES = st.sampled_from([Decimal("5"), Decimal("18"), Decimal("40")])
AMOUNTS = st.integers(min_value=0, max_value=10**12)  # up to ₹1,000 crore in paise


def test_rupees_to_paise() -> None:
    assert rupees(1) == 100
    assert rupees("1250.50") == 125050
    assert rupees("0.005") == 1  # half a paisa rounds up


def test_percent_of_rounds_half_up() -> None:
    assert percent_of(1000, Decimal("18")) == 180
    assert percent_of(5, Decimal("50")) == 3  # 2.5 paise -> 3


def test_tax_split_within_and_between_states() -> None:
    assert tax_split(10000, Decimal("18"), intra_state=True) == (900, 900, 0)
    assert tax_split(10000, Decimal("18"), intra_state=False) == (0, 0, 1800)


@given(AMOUNTS, RATES)
def test_cgst_plus_sgst_is_within_a_paisa_of_igst(taxable: int, rate: Decimal) -> None:
    cgst, sgst, _ = tax_split(taxable, rate, intra_state=True)
    _, _, igst = tax_split(taxable, rate, intra_state=False)
    assert cgst == sgst
    assert abs((cgst + sgst) - igst) <= 1


def test_format_rupees() -> None:
    assert format_rupees(123456) == "₹1,234.56"
    assert format_rupees(-5) == "-₹0.05"
