import datetime as dt
import json
from decimal import Decimal
from pathlib import Path

import pytest

from invoiceguard.config import load_settings, load_state_names
from invoiceguard.domain import Invoice
from invoiceguard.evaluation.extraction import LINE_CELLS, same, truth_fields
from invoiceguard.evaluation.stats import pct_with_ci, percentile, wilson
from invoiceguard.extraction.engines import group_words
from invoiceguard.extraction.fields import (
    classify,
    map_fields,
    parse_amount,
    parse_date,
    parse_state,
)
from invoiceguard.extraction.gstin_repair import REPAIRED_CONFIDENCE
from invoiceguard.extraction.pipeline import extract
from invoiceguard.extraction.schema import Segment

SAMPLE = Path(__file__).resolve().parents[1] / "data" / "synthetic" / "sample"
STATES = load_state_names()


def seg(
    text: str, x0: float, y: float, x1: float | None = None, conf: float = 1.0, h: float = 0.012
) -> Segment:
    return Segment(
        text=text,
        x0=x0,
        y0=y,
        x1=x1 if x1 is not None else x0 + 0.01 * len(text),
        y1=y + h,
        conf=conf,
    )


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("INR 5,94,436.00", "594436.00"),
        ("Rs. 1,18,000.00", "118000.00"),
        ("118,000.00", "118000.00"),
        ("-0.23", "-0.23"),
        ("INR -0.23", "-0.23"),
        ("₹ 25,000", "25000"),
    ],
)
def test_amounts_in_indian_and_international_format(text: str, value: str) -> None:
    assert parse_amount(text) == Decimal(value)


@pytest.mark.parametrize("text", ["abc", "12 Nos", "1,2,3x", ""])
def test_non_amounts_are_rejected(text: str) -> None:
    assert parse_amount(text) is None


@pytest.mark.parametrize(
    "text", ["24-05-2025", "24/05/2025", "24.05.2025", "24 May 2025", "Dated: 24 May 2025"]
)
def test_date_formats(text: str) -> None:
    assert parse_date(text) == dt.date(2025, 5, 24)


@pytest.mark.parametrize("text", ["Tamil Nadu (33)", "33-Tamil Nadu", "Tamil Nadu", "Tamil Nadoo"])
def test_place_of_supply(text: str) -> None:
    assert parse_state(text, STATES) == "33"


@pytest.mark.parametrize(
    ("text", "key", "rest"),
    [
        ("Total before tax", "subtotal", "before tax"[:0]),
        ("Total", "total", ""),
        ("Invoice Total", "total", ""),
        ("Invoice No: X1", "invoice_number", "X1"),
        ("Inv # MSX00004", "invoice_number", "MSX00004"),
        ("Dated: 05-09-2025", "invoice_date", "05-09-2025"),
        ("POS: Karnataka", "place_of_supply", "Karnataka"),
        ("Post Office", None, None),  # "pos" must be a whole word
    ],
)
def test_labels_longest_match_wins(text: str, key: str | None, rest: str | None) -> None:
    found = classify(text)
    if key is None:
        assert found is None
    else:
        assert found is not None and found[0] == key
        if rest:
            assert found[1] == rest


def test_word_grouping_scales_with_font_size() -> None:
    # Courier-like: big gaps between words of one phrase, at a big font size.
    big = [seg("Maharaj", 0.10, 0.05, 0.25, h=0.02), seg("Computers", 0.27, 0.05, 0.45, h=0.02)]
    assert [s.text for s in group_words(big, aspect=842 / 595)] == ["Maharaj Computers"]
    # Small font, same gap: separate columns.
    small = [seg("Qty", 0.10, 0.5, 0.13, h=0.006), seg("Unit", 0.15, 0.5, 0.18, h=0.006)]
    assert len(group_words(small, aspect=842 / 595)) == 2


def _invoice_segments() -> list[Segment]:
    return [
        seg("Acme Traders", 0.05, 0.03, 0.40, h=0.02),
        seg("GSTIN: 33AAPFU0939F1ZK", 0.05, 0.07),
        seg("Bill To:", 0.05, 0.15),
        seg("Invoice No: AT/25-26/0007", 0.55, 0.15),
        seg("Demo Buyer Industries", 0.05, 0.17),
        seg("Date: 24-05-2025", 0.55, 0.17),
        seg("GSTIN: 29AAPFU0939F1ZV", 0.05, 0.19),
        seg("Place of Supply: Karnataka (29)", 0.55, 0.19),
        seg("Description", 0.05, 0.30),
        seg("HSN/SAC", 0.40, 0.30),
        seg("Qty", 0.55, 0.30),
        seg("Rate", 0.65, 0.30),
        seg("GST", 0.75, 0.30),
        seg("%", 0.79, 0.30),
        seg("Amount", 0.85, 0.30),
        seg("Laptop", 0.05, 0.32),
        seg("8471", 0.40, 0.32),
        seg("2", 0.56, 0.32),
        seg("50,000.00", 0.62, 0.32),
        seg("18", 0.76, 0.32),
        seg("1,00,000.00", 0.84, 0.32),
        seg("Total before tax", 0.55, 0.40),
        seg("1,00,000.00", 0.84, 0.40),
        seg("IGST @ 18%", 0.55, 0.42),
        seg("18,000.00", 0.84, 0.42),
        seg("Total", 0.55, 0.44),
        seg("INR 1,18,000.00", 0.82, 0.44),
    ]


def test_map_fields_on_a_hand_built_invoice() -> None:
    segments = _invoice_segments()
    result = map_fields(segments, segments, "test", STATES, from_ocr=False)
    assert result.supplier_name.value == "Acme Traders"
    assert result.invoice_number.value == "AT/25-26/0007"
    assert result.invoice_date.value == dt.date(2025, 5, 24)
    assert result.place_of_supply.value == "29"
    assert result.buyer_gstin.value == "29AAPFU0939F1ZV"
    assert result.subtotal.value == Decimal("100000.00")
    assert result.igst.value == Decimal("18000.00")
    assert result.total.value == Decimal("118000.00")  # not the subtotal
    assert len(result.lines) == 1
    line = result.lines[0]
    assert (line.hsn_sac.value, line.quantity.value, line.tax_rate.value) == (
        "8471",
        Decimal(2),
        Decimal(18),
    )


def test_pdf_text_never_repairs_gstins() -> None:
    """Exact text must be reported as printed, so rules can flag a really invalid GSTIN."""
    segments = _invoice_segments()  # supplier GSTIN ends in K: invalid check character
    exact = map_fields(segments, segments, "pdf_text", STATES, from_ocr=False)
    assert exact.supplier_gstin.value == "33AAPFU0939F1ZK"
    ocr = map_fields(segments, segments, "paddle", STATES, from_ocr=True)
    assert ocr.supplier_gstin.confidence <= REPAIRED_CONFIDENCE


def test_repaired_values_always_go_to_a_human() -> None:
    assert load_settings().extraction.min_field_confidence > REPAIRED_CONFIDENCE


def test_sample_pdfs_extract_exactly() -> None:
    invoices = {
        i["id"]: Invoice.model_validate(i)
        for i in json.loads((SAMPLE / "invoices.json").read_text(encoding="utf-8"))
    }
    labels = [
        e
        for e in json.loads((SAMPLE / "labels.json").read_text(encoding="utf-8"))
        if e["file"].endswith(".pdf")
    ]
    assert labels
    for entry in labels:
        result = extract(SAMPLE / entry["file"])
        truth = invoices[entry["invoice_id"]]
        for name, want in truth_fields(truth).items():
            assert same(name, getattr(result, name).value, want), (entry["invoice_id"], name)
        assert len(result.lines) == len(truth.lines)
        for got, want in zip(result.lines, truth.lines, strict=True):
            for cell in LINE_CELLS:
                assert same(cell, getattr(got, cell).value, getattr(want, cell)), (
                    entry["invoice_id"],
                    cell,
                )


def test_unknown_engine_and_wrong_file_type_fail_clearly() -> None:
    pdf = next(SAMPLE.glob("files/*.pdf"))
    image = next(SAMPLE.glob("files/*.png"))
    with pytest.raises(ValueError, match="unknown engine"):
        extract(pdf, "magic")
    with pytest.raises(ValueError, match="needs a PDF"):
        extract(image, "pdf_text")


def test_wilson_interval() -> None:
    low, high = wilson(95, 100)
    assert 0.88 < low < 0.90 and 0.97 < high < 0.99
    assert wilson(0, 0) == (0.0, 1.0)
    assert pct_with_ci(0, 0) == "n/a"
    assert percentile([1.0, 2.0, 3.0, 4.0], 0.5) == 2.5


def test_paddle_line_boxes_split_into_words() -> None:
    from invoiceguard.extraction.engines import split_line_box

    box = seg("1 3923Plastic crate", 0.10, 0.5, 0.29)
    words = split_line_box(box)
    assert [w.text for w in words] == ["1", "3923", "Plastic", "crate"]
    assert words[0].x0 == box.x0
    assert all(a.x1 <= b.x0 + 1e-9 for a, b in zip(words, words[1:], strict=False))


def test_skew_is_the_median_text_slope() -> None:
    from invoiceguard.extraction.engines import _skew

    flat = [[(0, 10), (100, 10)]] * 3
    tilted = [[(0, 10), (100, 12)], [(0, 50), (200, 54)], [(0, 0), (10, 9)]]  # last: implausible
    assert _skew(flat) == 0.0
    assert abs(_skew(tilted) - 0.02) < 1e-9


def test_numeric_run_splits_into_cells() -> None:
    words = [
        seg("Rate", 0.60, 0.30, 0.70),
        seg("GST", 0.75, 0.30, 0.80),
        seg("Amount", 0.85, 0.30, 0.95),
        seg("Description", 0.05, 0.30, 0.20),
        seg("Item", 0.05, 0.32, 0.10),
        seg("27,641.74", 0.62, 0.32, 0.705),
        seg("18", 0.712, 0.32, 0.73),
        seg("27,641.74", 0.86, 0.32, 0.95),
    ]
    from invoiceguard.extraction.fields import line_items

    rows, _ = line_items(words)
    assert rows[0].unit_price.value == Decimal("27641.74")
    assert rows[0].tax_rate.value == Decimal(18)


def test_row_alignment_does_not_cascade() -> None:
    from invoiceguard.domain import LineItem
    from invoiceguard.evaluation.extraction import align_rows
    from invoiceguard.extraction.schema import ExtractedLine, FieldValue

    def truth(desc: str, amount: str) -> LineItem:
        return LineItem(
            description=desc,
            hsn_sac="8471",
            quantity=Decimal(1),
            unit="Nos",
            unit_price=Decimal(amount),
            tax_rate=Decimal(18),
            amount=Decimal(amount),
        )

    def got(desc: str, amount: str) -> ExtractedLine:
        return ExtractedLine(
            description=FieldValue[str](value=desc),
            amount=FieldValue[Decimal](value=Decimal(amount)),
        )

    want = [truth("Laptop", "100"), truth("Mouse", "5"), truth("Monitor", "50")]
    # The middle row was dropped: the third row must still pair with the third truth row.
    assert align_rows([got("Laptop", "100"), got("Monitor", "50")], want) == {0: 0, 2: 1}


def test_unread_ocr_fields_send_the_invoice_to_a_human() -> None:
    from invoiceguard.extraction.pipeline import needs_human_extraction
    from invoiceguard.extraction.schema import ExtractedInvoice

    empty = ExtractedInvoice(engine="paddle")
    reasons = needs_human_extraction(empty, 0.85)
    assert "not read: total" in reasons and "no line items read" in reasons
    assert needs_human_extraction(ExtractedInvoice(engine="pdf_text"), 0.85) == []
