import datetime as dt
from decimal import Decimal

import pytest

from invoiceguard.domain import Invoice, LineItem, Party
from invoiceguard.extraction.schema import ExtractedInvoice, ExtractedLine, FieldValue
from invoiceguard.rules.checks import financial_year
from invoiceguard.rules.engine import default_context, run_rules
from invoiceguard.rules.gstin import make_gstin
from invoiceguard.rules.types import RuleContext, RuleInvoice

AS_OF = dt.date(2026, 9, 30)
SUPPLIER_GSTIN = make_gstin("33", "AAPFU0939F")
BUYER_GSTIN = make_gstin("29", "AABCB1234C")


def invoice(**changes: object) -> Invoice:
    """A correct inter-state invoice: Tamil Nadu supplier, Karnataka buyer, laptop at 18%."""
    base = Invoice(
        id="INV1",
        number="AT/25-26/0007",
        date=dt.date(2025, 12, 1),
        supplier_id="S1",
        supplier=Party(name="Acme", gstin=SUPPLIER_GSTIN, state_code="33", address="Chennai"),
        buyer=Party(name="Buyer", gstin=BUYER_GSTIN, state_code="29", address="Bengaluru"),
        place_of_supply="29",
        po_number="PO/25/1",
        lines=[
            LineItem(
                description="Laptop",
                hsn_sac="8471",
                quantity=Decimal(2),
                unit="Nos",
                unit_price=Decimal("50000.00"),
                tax_rate=Decimal(18),
                amount=Decimal("100000.00"),
            )
        ],
        subtotal=Decimal("100000.00"),
        cgst=Decimal("0.00"),
        sgst=Decimal("0.00"),
        igst=Decimal("18000.00"),
        round_off=Decimal("0.00"),
        total=Decimal("118000.00"),
    )
    return base.model_copy(update=changes, deep=True)


def codes(inv: Invoice, ctx: RuleContext | None = None) -> set[str]:
    ctx = ctx or default_context(AS_OF)
    return {f.code for f in run_rules(RuleInvoice.from_domain(inv), ctx) if f.severity != "info"}


def test_a_correct_invoice_raises_nothing() -> None:
    assert codes(invoice()) == set()


def _line(**changes: object) -> list[LineItem]:
    return [invoice().lines[0].model_copy(update=changes)]


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        (
            {
                "supplier": Party(
                    name="A", gstin=SUPPLIER_GSTIN[:14] + "0", state_code="33", address="x"
                )
            },
            "GSTIN_INVALID",
        ),
        (
            {"cgst": Decimal("9000.00"), "sgst": Decimal("9000.00"), "igst": Decimal("0.00")},
            "TAX_SPLIT_WRONG",
        ),
        (
            {
                "lines": _line(tax_rate=Decimal(5), amount=Decimal("100000.00")),
                "igst": Decimal("5000.00"),
                "total": Decimal("105000.00"),
            },
            "TAX_RATE_MISMATCH",
        ),
        ({"total": Decimal("118500.00")}, "TOTAL_MISMATCH"),
        ({"lines": _line(amount=Decimal("90000.00"))}, "TOTAL_MISMATCH"),
        ({"buyer": Party(name="B", gstin=None, state_code="29", address="x")}, "FIELD_MISSING"),
        ({"lines": _line(hsn_sac=None)}, "FIELD_MISSING"),
        ({"place_of_supply": "27"}, "PLACE_OF_SUPPLY_SUSPECT"),
        ({"date": dt.date(2026, 12, 1)}, "DATE_SUSPECT"),
    ],
)
def test_each_injected_error_raises_its_code(changes: dict[str, object], expected: str) -> None:
    assert expected in codes(invoice(**changes))


def test_intra_state_needs_equal_halves() -> None:
    intra = invoice(
        place_of_supply="33",
        buyer=Party(name="B", gstin=make_gstin("33", "AABCB1234C"), state_code="33", address="x"),
        cgst=Decimal("9000.00"),
        sgst=Decimal("9000.00"),
        igst=Decimal("0.00"),
    )
    assert codes(intra) == set()
    assert "TAX_SPLIT_WRONG" in codes(
        intra.model_copy(
            update={"igst": Decimal("18000.00"), "cgst": Decimal(0), "sgst": Decimal(0)}
        )
    )


def test_rate_follows_the_invoice_date() -> None:
    """8471 changed on 22 Sep 2025; a pre-change invoice at the old rate is correct."""
    ctx = default_context(AS_OF)
    old_rate = ctx.rates.rate_for("8471", dt.date(2025, 9, 1))
    new_rate = ctx.rates.rate_for("8471", dt.date(2025, 12, 1))
    assert old_rate is not None and new_rate is not None
    if old_rate != new_rate:  # charging the old rate after the change is a stale-rate error
        stale = invoice(lines=_line(tax_rate=old_rate))
        assert "TAX_RATE_MISMATCH" in codes(stale)


def test_unknown_hsn_is_info_only() -> None:
    findings = run_rules(
        RuleInvoice.from_domain(invoice(lines=_line(hsn_sac="9999"))), default_context(AS_OF)
    )
    assert [(f.code, f.severity) for f in findings if f.code == "TAX_RATE_MISMATCH"] == [
        ("TAX_RATE_MISMATCH", "info")
    ]


def test_exact_duplicate_needs_same_financial_year() -> None:
    ctx = default_context(AS_OF)
    first = RuleInvoice.from_domain(invoice())
    again = RuleInvoice.from_domain(invoice(id="INV2", date=dt.date(2026, 1, 5)))
    next_year = RuleInvoice.from_domain(invoice(id="INV3", date=dt.date(2026, 5, 1)))
    assert "DUPLICATE" not in {f.code for f in run_rules(first, ctx)}
    assert "DUPLICATE" in {f.code for f in run_rules(again, ctx)}
    assert "DUPLICATE" not in {f.code for f in run_rules(next_year, ctx)}
    assert financial_year(dt.date(2026, 3, 31)) == 2025


def test_b2c_mode_does_not_need_a_buyer_gstin() -> None:
    no_buyer = invoice(buyer=Party(name="B", gstin=None, state_code="29", address="x"))
    assert "FIELD_MISSING" not in codes(no_buyer, default_context(AS_OF, b2c=True))


def test_unreadable_fields_are_not_reported_missing() -> None:
    """Label found, value unreadable: that's a human-extraction case, not FIELD_MISSING."""
    ext = ExtractedInvoice(
        engine="paddle",
        supplier_gstin=FieldValue[str](value=SUPPLIER_GSTIN, confidence=1, raw=SUPPLIER_GSTIN),
        buyer_gstin=FieldValue[str](value=None, confidence=0, raw="29AA?!"),
        invoice_number=FieldValue[str](value="X1", confidence=1, raw="X1"),
        invoice_date=FieldValue[dt.date](
            value=dt.date(2025, 12, 1), confidence=1, raw="01-12-2025"
        ),
        place_of_supply=FieldValue[str](value="29", confidence=1, raw="Karnataka"),
        lines=[
            ExtractedLine(
                description=FieldValue[str](value="Laptop"),
                hsn_sac=FieldValue[str](value="8471", raw="8471"),
            )
        ],
    )
    rule_inv = RuleInvoice.from_extracted("INV1", ext)
    assert "buyer_gstin" in rule_inv.unreadable
    assert rule_inv.cgst == Decimal(0)  # not printed means zero
    findings = run_rules(rule_inv, default_context(AS_OF))
    assert "FIELD_MISSING" not in {f.code for f in findings}


def test_findings_carry_evidence() -> None:
    bad = invoice(total=Decimal("118500.00"))
    (finding,) = [
        f
        for f in run_rules(RuleInvoice.from_domain(bad), default_context(AS_OF))
        if f.code == "TOTAL_MISMATCH"
    ]
    assert "total" in finding.evidence and finding.severity == "error"
