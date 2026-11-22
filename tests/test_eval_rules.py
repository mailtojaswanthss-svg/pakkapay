"""H1 counting: did OCR change a number, and did the arithmetic rules notice?"""

import datetime as dt
from decimal import Decimal

from invoiceguard.evaluation.rules import RuleScore, ocr_changed_a_number, track_h1
from invoiceguard.rules.engine import default_context
from invoiceguard.rules.types import RuleInvoice, RuleLine

CTX = default_context(dt.date(2026, 9, 30))


def invoice(**changes: object) -> RuleInvoice:
    """One laptop line, inter-state, adds up exactly."""
    base = RuleInvoice(
        id="INV1",
        number="AT/0007",
        date=dt.date(2025, 12, 1),
        supplier_gstin="33AAPFU0939F1ZV",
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


def test_a_perfect_reading_changed_nothing() -> None:
    assert not ocr_changed_a_number(invoice(), invoice())


def test_a_misread_amount_is_a_change_but_an_unread_one_is_not() -> None:
    assert ocr_changed_a_number(invoice(total=Decimal("890000")), invoice())
    assert not ocr_changed_a_number(invoice(total=None), invoice())


def test_a_lost_line_item_row_is_a_change() -> None:
    assert ocr_changed_a_number(invoice(lines=[]), invoice())


def test_arithmetic_rules_catch_a_misread_total_and_leave_a_good_reading_alone() -> None:
    score = RuleScore()
    track_h1(invoice(total=Decimal("890000")), invoice(), False, CTX, score)
    track_h1(invoice(), invoice(), False, CTX, score)
    assert (score.h1_changed, score.h1_flagged, score.h1_caught) == (1, 1, 1)
    assert (score.h1_unchanged, score.h1_false_flags) == (1, 0)


def test_a_change_the_arithmetic_misses_is_still_caught_if_the_gate_routed_it() -> None:
    line = (
        invoice()
        .lines[0]
        .model_copy(update={"quantity": Decimal(20), "unit_price": Decimal(25000)})
    )
    score = RuleScore()
    track_h1(invoice(lines=[line]), invoice(), True, CTX, score)  # 20 x 25,000 still adds up
    assert (score.h1_changed, score.h1_flagged, score.h1_caught) == (1, 0, 1)


def test_a_misread_hsn_code_is_not_a_number_the_arithmetic_uses() -> None:
    line = invoice().lines[0].model_copy(update={"hsn_sac": "8443"})
    assert not ocr_changed_a_number(invoice(lines=[line]), invoice())
