"""Every hard bound (PLAN.md, Part 5): one test that it holds, one that it bites.

`violations` is the independent re-check the payout executor will run again,
so each bound is also tested from that side: a decision that breaks it is caught.
"""

from datetime import date, timedelta

from builders import AS_OF, DAY, V_IN, V_OUT, invoice
from hypothesis import given
from hypothesis import strategies as st

from invoiceguard.config import load_settings
from invoiceguard.domain import Action, InvoiceStatus, PurchaseInvoice, rupees
from invoiceguard.policy import (
    LEGAL_BASIS,
    Decision,
    Rules,
    apply_bounds,
    decide,
    review_by,
    violations,
)

S = InvoiceStatus
RULES = Rules(
    vendor_cap=rupees(25_000),
    batch_cap=rupees(40_000),
    hold_review_days=150,
    min_confidence=0.7,
    second_approval_above=rupees(500_000),
)
INV = invoice("I1", "INV-1")  # ₹10,000 + ₹1,800 GST
TAX, TOTAL = INV.tax_paise, INV.total_paise


def bound(
    decisions: list[Decision],
    invoices: list[PurchaseInvoice],
    confidence: dict[str, float] | None = None,
    as_of: date = AS_OF,
) -> tuple[Decision, ...]:
    by_id = {i.invoice_id: i for i in invoices}
    return apply_bounds(decisions, by_id, rules=RULES, as_of=as_of, confidence=confidence or {})


def check(
    decisions: tuple[Decision, ...] | list[Decision],
    invoices: list[PurchaseInvoice],
    paid: dict[str, int] | None = None,
    as_of: date = AS_OF,
) -> list[str]:
    by_id = {i.invoice_id: i for i in invoices}
    return violations(decisions, by_id, paid or {}, rules=RULES, as_of=as_of)


def test_settings_load_the_policy_rules() -> None:
    rules = Rules.from_settings(load_settings())
    assert rules.vendor_cap == rupees(2_000_000) and rules.batch_cap == rupees(15_000_000)
    assert rules.hold_review_days == 150 and rules.min_confidence == 0.9


def test_every_status_carries_a_legal_basis() -> None:
    assert set(LEGAL_BASIS) == set(S)
    assert "r.37A" in decide(INV, S.SUPPLIER_3B_NOT_FILED, paid=0).legal_basis


# --- B1: never more than outstanding -------------------------------------------------


@given(
    paid=st.lists(st.integers(min_value=1, max_value=TOTAL), max_size=4),
    status=st.sampled_from(list(S)),
)
def test_b1_never_releases_more_than_outstanding(paid: list[int], status: InvoiceStatus) -> None:
    already = sum(paid)
    d = decide(INV, status, paid=already, tax_short_paise=rupees(200))
    assert d.release_paise + d.hold_paise <= max(0, TOTAL - already)
    assert check([d], [INV], {"I1": already}) == []


def test_b1_a_hold_never_exceeds_what_is_still_owed() -> None:
    # Prior payouts cover all but ₹500, less than the GST: hold only what is owed.
    d = decide(INV, S.NOT_IN_2B, paid=TOTAL - rupees(500))
    assert d.hold_paise == rupees(500) and d.release_paise == 0


def test_b1_is_caught_when_broken() -> None:
    over = decide(INV, S.MATCHED, paid=0).model_copy(update={"release_paise": TOTAL + 1})
    assert any(v.startswith("B1") for v in check([over], [INV]))
    paid = decide(INV, S.MATCHED, paid=0)  # computed as if nothing was paid
    assert any(v.startswith("B1") for v in check([paid], [INV], {"I1": rupees(5_000)}))


# --- B2: only GST is ever held -----------------------------------------------------


@given(short=st.integers(min_value=-TOTAL, max_value=TOTAL * 3), status=st.sampled_from(list(S)))
def test_b2_a_hold_covers_gst_only(short: int, status: InvoiceStatus) -> None:
    d = decide(INV, status, paid=0, tax_short_paise=short)
    assert d.hold_paise <= TAX
    if d.action in {Action.RELEASE_FULL, Action.RELEASE_WITH_GST_HOLD}:
        assert d.release_paise >= TOTAL - TAX  # the taxable value always goes out
    assert check([d], [INV]) == []


def test_b2_is_caught_when_broken() -> None:
    d = decide(INV, S.NOT_IN_2B, paid=0)
    too_much = d.model_copy(update={"hold_paise": TAX + 1, "release_paise": TOTAL - TAX - 1})
    found = check([too_much], [INV])
    assert any("hold is more than the GST" in v for v in found)
    assert any("taxable value is held" in v for v in found)


# --- B3 and B4: caps ---------------------------------------------------------------


def _three_invoices() -> list[PurchaseInvoice]:
    return [invoice(f"I{n}", f"INV-{n}") for n in range(1, 4)]  # ₹11,800 each, one vendor


def test_b3_the_vendor_cap_escalates_the_rest() -> None:
    invs = _three_invoices()
    out = bound([decide(i, S.MATCHED, paid=0) for i in invs], invs)
    assert [d.action for d in out] == [Action.RELEASE_FULL, Action.RELEASE_FULL, Action.ESCALATE]
    assert out[2].bounds == ("B3",) and out[2].release_paise == 0
    assert out[2].status is S.MATCHED  # the finding stands; only the money waits for a person
    assert check(out, invs) == []


def test_b4_the_batch_cap_escalates_the_rest() -> None:
    invs = [
        invoice("I1", "A-1"),
        invoice("I2", "A-2"),
        invoice("I3", "B-1", V_OUT),
        invoice("I4", "B-2", V_OUT),
    ]
    out = bound([decide(i, S.MATCHED, paid=0) for i in invs], invs)
    released = [d for d in out if d.release_paise]
    assert sum(d.release_paise for d in released) <= RULES.batch_cap
    assert [d.bounds for d in out] == [(), (), (), ("B4",)]
    assert check(out, invs) == []


def test_caps_are_filled_in_invoice_order_whatever_the_input_order() -> None:
    invs = _three_invoices()
    decisions = [decide(i, S.MATCHED, paid=0) for i in invs]
    assert bound(decisions, invs) == bound(list(reversed(decisions)), invs)


def test_b3_and_b4_are_caught_when_broken() -> None:
    invs = _three_invoices()
    unbounded = [decide(i, S.MATCHED, paid=0) for i in invs]  # ₹35,400 to one vendor
    assert any(v.startswith("B3") for v in check(unbounded, invs))
    many = [invoice(f"I{n}", f"X-{n}", V_IN if n % 2 else V_OUT) for n in range(1, 5)]
    assert any(
        v.startswith("B4") for v in check([decide(i, S.MATCHED, paid=0) for i in many], many)
    )


# --- B5: low confidence never releases ------------------------------------------------


def test_b5_just_below_the_threshold_escalates_and_at_it_releases() -> None:
    d = decide(INV, S.MATCHED, paid=0)
    low = bound([d], [INV], {"I1": 0.6999})[0]
    assert low.action is Action.ESCALATE and low.status is S.UNRESOLVED and low.bounds == ("B5",)
    assert bound([d], [INV], {"I1": 0.70})[0].action is Action.RELEASE_FULL


def test_b5_leaves_rule_decisions_alone() -> None:
    # No confidence means the decision did not come from a model.
    assert bound([decide(INV, S.MATCHED, paid=0)], [INV])[0].action is Action.RELEASE_FULL


# --- B9: block means zero ------------------------------------------------------------


def test_b9_block_moves_no_money() -> None:
    d = decide(INV, S.DUPLICATE, paid=0)
    assert d.action is Action.BLOCK and d.release_paise == d.hold_paise == 0
    leaky = d.model_copy(update={"release_paise": 100})
    assert any(v.startswith("B9") for v in check([leaky], [INV]))


# --- B10: a hold past its review-by date ------------------------------------------------


def test_b10_every_hold_gets_a_review_by_date() -> None:
    out = bound([decide(INV, S.NOT_IN_2B, paid=0)], [INV])[0]
    assert out.hold_review_by == DAY + timedelta(days=150) == review_by(INV, RULES)


def test_b10_a_hold_past_its_review_date_escalates() -> None:
    d = decide(INV, S.NOT_IN_2B, paid=0)
    due = review_by(INV, RULES)
    assert (
        bound([d], [INV], as_of=due - timedelta(days=1))[0].action is Action.RELEASE_WITH_GST_HOLD
    )
    late = bound([d], [INV], as_of=due)[0]
    assert late.action is Action.ESCALATE and late.bounds == ("B10",) and late.hold_paise == 0
    assert any(v.startswith("B10") for v in check([d], [INV], as_of=due))


# --- together --------------------------------------------------------------------------


@given(
    statuses=st.lists(st.sampled_from(list(S)), min_size=1, max_size=8),
    confidences=st.lists(st.floats(min_value=0, max_value=1), min_size=8, max_size=8),
    days_late=st.integers(min_value=-30, max_value=300),
)
def test_bounded_decisions_never_break_a_bound(
    statuses: list[InvoiceStatus], confidences: list[float], days_late: int
) -> None:
    invs = [invoice(f"I{n}", f"N-{n}", V_IN if n % 3 else V_OUT) for n in range(len(statuses))]
    decisions = [
        decide(i, s, paid=0, tax_short_paise=rupees(300))
        for i, s in zip(invs, statuses, strict=True)
    ]
    conf = {i.invoice_id: c for i, c in zip(invs, confidences, strict=False) if c < 0.5}
    as_of = DAY + timedelta(days=days_late)
    out = bound(decisions, invs, conf, as_of=as_of)
    assert check(out, invs, as_of=as_of) == []
    for before, after in zip(sorted(decisions, key=lambda d: d.invoice_id), out, strict=True):
        assert after.release_paise <= before.release_paise  # bounds only ever lower a release
