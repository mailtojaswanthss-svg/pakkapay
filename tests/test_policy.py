"""The action table: status -> action and amounts, and the money it may never break."""

import pytest
from builders import invoice, payout
from hypothesis import given
from hypothesis import strategies as st

from invoiceguard.domain import Action, InvoiceStatus, rupees
from invoiceguard.policy import decide, paid_so_far

S = InvoiceStatus
INV = invoice("I1", "INV-1")  # ₹10,000 + 18% GST within the state
TAX = INV.tax_paise
TOTAL = INV.total_paise


@pytest.mark.parametrize(
    ("status", "action", "hold", "release"),
    [
        (S.MATCHED, Action.RELEASE_FULL, 0, TOTAL),
        (S.NOT_IN_2B, Action.RELEASE_WITH_GST_HOLD, TAX, TOTAL - TAX),
        (S.SUPPLIER_3B_NOT_FILED, Action.RELEASE_WITH_GST_HOLD, TAX, TOTAL - TAX),
        (S.DUPLICATE, Action.BLOCK, 0, 0),
        (S.WRONG_GSTIN, Action.ESCALATE, 0, 0),
        (S.CREDIT_NOTE, Action.ESCALATE, 0, 0),
        (S.UNRESOLVED, Action.ESCALATE, 0, 0),
    ],
)
def test_action_table(status: InvoiceStatus, action: Action, hold: int, release: int) -> None:
    d = decide(INV, status, paid=0)
    assert (d.action, d.hold_paise, d.release_paise) == (action, hold, release)


def test_tax_mismatch_holds_only_the_shortfall() -> None:
    d = decide(INV, S.TAX_MISMATCH, paid=0, tax_short_paise=rupees(150))
    assert (d.action, d.hold_paise, d.release_paise) == (
        Action.RELEASE_WITH_GST_HOLD,
        rupees(150),
        TOTAL - rupees(150),
    )


def test_a_hold_never_exceeds_the_gst() -> None:
    assert decide(INV, S.TAX_MISMATCH, paid=0, tax_short_paise=TAX * 5).hold_paise == TAX
    assert decide(INV, S.TAX_MISMATCH, paid=0, tax_short_paise=-500).hold_paise == 0


def test_prior_payouts_reduce_the_release() -> None:
    assert decide(INV, S.MATCHED, paid=rupees(4000)).release_paise == TOTAL - rupees(4000)
    assert decide(INV, S.NOT_IN_2B, paid=rupees(4000)).release_paise == TOTAL - rupees(4000) - TAX
    assert decide(INV, S.MATCHED, paid=TOTAL + 1).release_paise == 0


def test_paid_so_far_matches_numbers_loosely() -> None:
    paid = paid_so_far([payout(rupees(100), "inv/001"), payout(rupees(50), "INV-1")])
    assert paid == {("V1", "INV1"): rupees(150)}


@given(
    taxable=st.integers(0, rupees(10_000_000)),
    paid=st.integers(0, rupees(20_000_000)),
    short=st.integers(-rupees(1000), rupees(10_000_000)),
    status=st.sampled_from(list(InvoiceStatus)),
)
def test_never_more_than_outstanding_and_hold_within_gst(
    taxable: int, paid: int, short: int, status: InvoiceStatus
) -> None:
    inv = invoice("I1", "INV-1", taxable=taxable)
    d = decide(inv, status, paid=paid, tax_short_paise=short)
    assert d.release_paise <= max(0, inv.total_paise - paid)  # B1, preview
    assert 0 <= d.hold_paise <= inv.tax_paise  # B2, preview
    if d.action in (Action.BLOCK, Action.ESCALATE):
        assert d.release_paise == 0
