"""PO matching, bank reconciliation and supplier history."""

import datetime as dt
from decimal import Decimal

from invoiceguard.config import load_settings
from invoiceguard.domain import BankTxn, Party, POLine, PurchaseOrder, Supplier
from invoiceguard.matching.data import MatchData
from invoiceguard.matching.history import History
from invoiceguard.matching.payments import PayInvoice, mentions, reconcile_payments
from invoiceguard.matching.po import match_po
from invoiceguard.rules.types import RuleInvoice, RuleLine

SETTINGS = load_settings().matching
GSTIN = "33AAPFU0939F1ZV"
D = dt.date


def rule_invoice(**changes: object) -> RuleInvoice:
    """10 laptops at 50,000 against PO/25/1."""
    base = RuleInvoice(
        id="INV1",
        number="AT/0007",
        date=D(2025, 12, 1),
        supplier_gstin=GSTIN,
        supplier_state="33",
        buyer_gstin=None,
        buyer_state="29",
        place_of_supply="29",
        po_number="PO/25/1",
        lines=[
            RuleLine(
                description="Laptop",
                hsn_sac="8471",
                quantity=Decimal(10),
                unit_price=Decimal("50000"),
                tax_rate=Decimal(18),
                amount=Decimal("500000"),
            )
        ],
        subtotal=Decimal("500000"),
        cgst=Decimal(0),
        sgst=Decimal(0),
        igst=Decimal("90000"),
        round_off=Decimal(0),
        total=Decimal("590000"),
    )
    return base.model_copy(update=changes, deep=True)


def with_line(**changes: object) -> RuleInvoice:
    inv = rule_invoice()
    inv.lines = [inv.lines[0].model_copy(update=changes)]
    return inv


def po(number: str = "PO/25/1", supplier_id: str = "S1", price: str = "50000") -> PurchaseOrder:
    return PurchaseOrder(
        id=number,
        number=number,
        supplier_id=supplier_id,
        buyer_gstin="29AABCB1234C1Z5",
        date=D(2025, 11, 1),
        valid_until=D(2026, 1, 30),
        lines=[
            POLine(
                description="Laptop",
                hsn_sac="8471",
                quantity=Decimal(10),
                unit="Nos",
                unit_price=Decimal(price),
            )
        ],
        total=Decimal("500000"),
    )


def data(*pos: PurchaseOrder) -> MatchData:
    supplier = Supplier(
        id="S1",
        party=Party(name="Acme Traders", gstin=GSTIN, state_code="33", address="Chennai"),
        category="it",
        items=["8471"],
        base_prices={},
        invoice_prefix="AT",
        number_style=1,
        layout_id="L1",
    )
    return MatchData({"S1": supplier}, list(pos) or [po()], [])


def po_codes(inv: RuleInvoice, d: MatchData | None = None) -> list[str]:
    return [f.code for f in match_po(inv, "S1", d or data(), SETTINGS).findings]


# ---------- PO match ----------


def test_invoice_that_agrees_with_its_po_raises_nothing() -> None:
    match = match_po(rule_invoice(), "S1", data(), SETTINGS)
    assert match.how == "exact"
    assert match.findings == []
    assert match.score == 1.0


def test_price_within_tolerance_passes_and_above_it_fails() -> None:
    assert po_codes(with_line(unit_price=Decimal("50900"))) == []  # 1.8% over, tolerance 2%
    assert po_codes(with_line(unit_price=Decimal("52600"))) == ["PO_MISMATCH"]  # 5.2% over


def test_billing_more_than_ordered_fails_but_a_part_delivery_passes() -> None:
    assert po_codes(with_line(quantity=Decimal(11))) == ["PO_MISMATCH"]
    assert po_codes(with_line(quantity=Decimal(4))) == []


def test_item_not_on_the_po_fails() -> None:
    assert po_codes(with_line(hsn_sac="9403", description="Office chair")) == ["PO_MISMATCH"]


def test_unknown_po_number_is_flagged_and_the_closest_po_is_suggested() -> None:
    d = data(po("PO/25/1"), po("PO/25/2", price="10"))
    match = match_po(rule_invoice(po_number="PO/25/99999"), "S1", d, SETTINGS)
    assert [f.code for f in match.findings] == ["PO_MISMATCH"]
    assert match.how == "suggested"
    assert match.po is not None and match.po.number == "PO/25/1"


def test_po_raised_on_another_supplier_is_flagged() -> None:
    assert po_codes(rule_invoice(), data(po(supplier_id="S2"))) == ["PO_MISMATCH"]


def test_invoice_dated_after_the_po_expired_is_date_suspect() -> None:
    assert po_codes(rule_invoice(date=D(2026, 3, 1))) == ["DATE_SUSPECT"]


# ---------- bank reconciliation ----------


def pay_invoice(id: str = "INV1", number: str = "AT/0007", total: str = "590000") -> PayInvoice:
    return PayInvoice(id, number, "Acme Traders", D(2025, 12, 1), Decimal(total))


PAID_ON = D(2025, 12, 20)


def txn(id: str, amount: str, reference: str, date: dt.date = PAID_ON) -> BankTxn:
    return BankTxn(
        id=id, date=date, amount=Decimal(amount), reference=reference, counterparty="ACME TRADERS"
    )


def test_reference_must_contain_the_whole_invoice_number() -> None:
    assert mentions("NEFT/123456/AT/0007", "AT/0007")
    assert mentions("imps-acme-at/0007", "AT/0007")
    assert not mentions("NEFT/123456/AT/00071", "AT/0007")
    assert not mentions("RTGS 123456 ACME", "AT/0007")


def test_payment_naming_the_invoice_for_the_full_total_matches() -> None:
    result = reconcile_payments([pay_invoice()], [txn("T1", "590000", "NEFT/1/AT/0007")], SETTINGS)
    assert result["INV1"].how == "reference"
    assert result["INV1"].findings == []


def test_split_payment_with_one_unlabelled_part_matches() -> None:
    txns = [txn("T1", "200000", "NEFT/1/AT/0007"), txn("T2", "390000", "RTGS 2 ACME")]
    result = reconcile_payments([pay_invoice()], txns, SETTINGS)
    assert [t.id for t in result["INV1"].txns] == ["T1", "T2"]
    assert result["INV1"].findings == []


def test_unlabelled_payment_for_the_exact_total_matches() -> None:
    result = reconcile_payments([pay_invoice()], [txn("T1", "590000", "RTGS 9 ACME")], SETTINGS)
    assert result["INV1"].how == "amount"


def test_invoice_with_no_payment_is_unpaid_not_a_mismatch() -> None:
    result = reconcile_payments([pay_invoice()], [], SETTINGS)
    assert result["INV1"].how == "unpaid"
    assert result["INV1"].findings == []


def test_payment_naming_the_invoice_for_the_wrong_amount_is_a_mismatch() -> None:
    result = reconcile_payments([pay_invoice()], [txn("T1", "560000", "NEFT/1/AT/0007")], SETTINGS)
    assert [f.code for f in result["INV1"].findings] == ["PAYMENT_MISMATCH"]


def test_right_amount_under_another_invoices_number_is_a_mismatch_on_the_right_invoice() -> None:
    """INV1 was paid, but the reference names INV2. INV2 (unpaid) must not be blamed."""
    invoices = [pay_invoice(), pay_invoice("INV2", "AT/0008", "120000")]
    result = reconcile_payments(invoices, [txn("T1", "590000", "NEFT/1/AT/0008")], SETTINGS)
    assert [f.code for f in result["INV1"].findings] == ["PAYMENT_MISMATCH"]
    assert result["INV2"].how == "unpaid"
    assert result["INV2"].findings == []


def test_one_payment_is_never_given_to_two_invoices() -> None:
    invoices = [pay_invoice(), pay_invoice("INV2", "AT/0008")]  # same total
    result = reconcile_payments(invoices, [txn("T1", "590000", "RTGS 9 ACME")], SETTINGS)
    assert sorted(m.how for m in result.values()) == ["amount", "unpaid"]


def test_payment_before_the_invoice_date_is_date_suspect() -> None:
    early = txn("T1", "590000", "NEFT/1/AT/0007", date=D(2025, 11, 20))
    result = reconcile_payments([pay_invoice()], [early], SETTINGS)
    assert [f.code for f in result["INV1"].findings] == ["DATE_SUSPECT"]


# ---------- supplier history ----------


def history() -> History:
    return History(SETTINGS, duplicate_window_days=7)


def seed(h: History, n: int = 4) -> None:
    """n ordinary invoices, a month apart, so there is a usual price."""
    for i in range(n):
        h.observe(rule_invoice(id=f"OLD{i}", number=f"AT/{i:04d}", date=D(2025, 6 + i, 1)), "S1")


def test_price_far_above_the_usual_is_an_anomaly() -> None:
    h = history()
    seed(h)
    view = h.observe(with_line(unit_price=Decimal("150000")), "S1")
    assert [f.code for f in view.findings] == ["PRICE_ANOMALY"]
    assert view.price_ratio == 3.0


def test_small_price_rise_is_not_an_anomaly() -> None:
    h = history()
    seed(h)
    assert h.observe(with_line(unit_price=Decimal("56000")), "S1").findings == []


def test_no_price_anomaly_without_enough_history() -> None:
    h = history()
    seed(h, n=2)
    assert h.observe(with_line(unit_price=Decimal("150000")), "S1").findings == []


def test_flagged_price_does_not_become_the_usual_price() -> None:
    h = history()
    seed(h)
    for i in range(5):
        inv = with_line(unit_price=Decimal("150000"), quantity=Decimal(i + 1))
        inv.id, inv.number, inv.date = f"BAD{i}", f"AT/9{i:03d}", D(2026, 1, 10 + i)
        assert [f.code for f in h.observe(inv, "S1").findings] == ["PRICE_ANOMALY"]


def test_same_invoice_under_a_new_number_within_a_week_is_a_duplicate() -> None:
    h = history()
    h.observe(rule_invoice(), "S1")
    again = rule_invoice(id="INV2", number="AT/0050", date=D(2025, 12, 4))
    assert [f.code for f in h.observe(again, "S1").findings] == ["DUPLICATE"]


def test_same_order_repeated_a_month_later_is_not_a_duplicate() -> None:
    h = history()
    h.observe(rule_invoice(), "S1")
    later = rule_invoice(id="INV2", number="AT/0050", date=D(2026, 1, 4))
    assert h.observe(later, "S1").findings == []
