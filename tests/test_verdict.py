"""Misread or real error: the verdict, with a fake second reader (no GPU needed)."""

import datetime as dt
import json
from decimal import Decimal
from pathlib import Path

from invoiceguard.config import load_state_names
from invoiceguard.evaluation.verdict import Row, same_problem, to_csv, to_markdown
from invoiceguard.extraction.schema import ExtractedInvoice, ExtractedLine, FieldValue
from invoiceguard.rules import checks
from invoiceguard.rules.engine import default_context
from invoiceguard.rules.types import Finding, RuleInvoice
from invoiceguard.verdict import Verdict, judge

CTX = default_context(dt.date(2026, 9, 30))
STATES = load_state_names()
IMAGE = Path("invoice.png")  # never opened: the fake reader ignores it
SUPPLIER = "19HWTPC1422Y1ZE"  # valid synthetic GSTINs
BUYER = "33QAHCD2768C1ZG"
TRUE_AMOUNTS = {"subtotal": "5,00,000.00", "igst": "90,000.00", "total": "5,90,000.00"}


class FakeReader:
    name = "fake"

    def __init__(self, answers: dict[str, str | None] | Exception) -> None:
        self.answers = answers
        self.prompts: list[str] = []

    def ask(self, prompt: str, image: Path | None = None) -> str:
        self.prompts.append(prompt)
        if isinstance(self.answers, Exception):
            raise self.answers
        return json.dumps(self.answers)


def amount(text: str) -> FieldValue[Decimal]:
    return FieldValue[Decimal](value=Decimal(text), confidence=0.99, raw=text)


def text(value: str | None) -> FieldValue[str]:
    return FieldValue[str](value=value, confidence=0.99, raw=value) if value else FieldValue[str]()


def ocr(total: str = "590000.00", number: str | None = "AT/0007") -> ExtractedInvoice:
    """What OCR read: one laptop line, inter-state (19 -> 33), IGST only."""
    line = ExtractedLine(
        description=text("Laptop"),
        hsn_sac=text("8471"),
        quantity=amount("10"),
        unit_price=amount("50000"),
        tax_rate=amount("18"),
        amount=amount("500000"),
    )
    return ExtractedInvoice(
        engine="paddle",
        supplier_gstin=text(SUPPLIER),
        buyer_gstin=text(BUYER),
        invoice_number=text(number),
        invoice_date=FieldValue[dt.date](
            value=dt.date(2025, 12, 1), confidence=0.99, raw="01-12-2025"
        ),
        place_of_supply=text("33"),
        subtotal=amount("500000.00"),
        igst=amount("90000.00"),
        total=amount(total),
        lines=[line],
    )


def verdicts(read: ExtractedInvoice, reader: FakeReader, *found: Finding) -> list[Verdict | None]:
    first = RuleInvoice.from_extracted("INV1", read)
    return judge(IMAGE, read, first, list(found), reader, CTX, STATES)


def total_finding(read: ExtractedInvoice) -> Finding:
    (finding,) = checks.total_mismatch(RuleInvoice.from_extracted("INV1", read), CTX)
    return finding


def test_a_misread_total_is_called_a_misread_when_the_second_reading_adds_up() -> None:
    read = ocr(total="890000.00")  # OCR turned a 5 into an 8
    (v,) = verdicts(read, FakeReader(TRUE_AMOUNTS), total_finding(read))
    assert v is not None and v.label == "misread"
    assert v.readings["total"] == ("890000.00", "590000.00")


def test_a_wrong_total_read_the_same_way_twice_is_a_real_error() -> None:
    read = ocr(total="591000.00")  # the invoice itself is wrong
    reader = FakeReader(TRUE_AMOUNTS | {"total": "5,91,000.00"})
    (v,) = verdicts(read, reader, total_finding(read))
    assert v is not None and v.label == "real_error"


def test_readings_that_differ_but_still_dont_add_up_are_unsure() -> None:
    read = ocr(total="890000.00")
    reader = FakeReader(TRUE_AMOUNTS | {"total": "5,80,000.00"})
    (v,) = verdicts(read, reader, total_finding(read))
    assert v is not None and v.label == "unsure"


def test_the_second_reader_is_never_shown_what_ocr_read() -> None:
    read = ocr(total="890000.00")
    reader = FakeReader(TRUE_AMOUNTS)
    verdicts(read, reader, total_finding(read))
    (prompt,) = reader.prompts
    assert "890000" not in prompt and "8,90,000" not in prompt
    assert "Do not calculate" in prompt


def test_a_field_ocr_missed_but_the_second_reader_found_is_a_misread() -> None:
    read = ocr(number=None)
    (missing,) = checks.field_missing(RuleInvoice.from_extracted("INV1", read), CTX)
    (found,) = verdicts(read, FakeReader({"invoice_number": "AT/0007"}), missing)
    (absent,) = verdicts(read, FakeReader({"invoice_number": None}), missing)
    assert found is not None and found.label == "misread"
    assert absent is not None and absent.label == "real_error"  # both readers: not printed


def test_findings_that_rest_on_line_items_are_never_called_real_errors() -> None:
    rate = Finding(code="TAX_RATE_MISMATCH", severity="error", message="x", evidence={"line": "1"})
    (v,) = verdicts(ocr(), FakeReader({}), rate)
    assert v is not None and v.label == "unsure"


def test_when_the_second_reader_fails_every_finding_is_unsure_and_says_why() -> None:
    read = ocr(total="890000.00")
    (v,) = verdicts(read, FakeReader(ConnectionError("ollama is down")), total_finding(read))
    assert v is not None and v.label == "unsure"
    assert "ConnectionError" in v.reason


def test_an_identical_file_is_a_real_duplicate_without_any_reading() -> None:
    same_file = Finding(
        code="DUPLICATE",
        severity="error",
        message="Same file as invoice UP-1",
        evidence={"first": "UP-1", "file_hash": "ab" * 32},
    )
    reader = FakeReader({})
    (v,) = verdicts(ocr(), reader, same_file)
    assert v is not None and v.label == "real_error"
    assert reader.prompts == []  # nothing to read, so no LLM call


def test_info_notes_get_no_verdict() -> None:
    note = Finding(code="TAX_RATE_MISMATCH", severity="info", message="not in the rate table")
    assert verdicts(ocr(), FakeReader({}), note) == [None]


def test_the_verdict_report_counts_the_dangerous_mistake_on_its_own_line() -> None:
    rows = [
        Row("I1", "TOTAL_MISMATCH", "misread", "misread", gated=False),
        Row("I2", "TOTAL_MISMATCH", "real_error", "real_error", gated=True),
        Row("I3", "FIELD_MISSING", "misread", "unsure", gated=False),
    ]
    report = {
        "commit": "abc1234",
        "split": "val",
        "engine": "paddle",
        "data_dir": "data/synthetic/full",
        "model": "qwen3.5:9b",
        "images": 5,
        "with_findings": 3,
        "median_seconds": 4.2,
        "rows": rows,
    }
    md = to_markdown(report, "Development numbers.")
    assert "| misread | 2 | 1 | 0 | 1 |" in md
    assert "| real_error | 1 | 0 | 1 | 0 |" in md
    assert "Real errors called *misread* (the dangerous mistake; want 0) | 0.0%" in md
    assert "2 of the 3 findings were on invoices that would have passed it" in md


def test_a_finding_is_only_a_real_error_if_the_same_problem_is_on_the_true_fields() -> None:
    buyer = Finding(
        code="GSTIN_INVALID", severity="error", message="b", evidence={"party": "buyer"}
    )
    supplier = Finding(
        code="GSTIN_INVALID", severity="error", message="s", evidence={"party": "supplier"}
    )
    assert same_problem(supplier, supplier)
    assert not same_problem(buyer, supplier)  # OCR broke the buyer's; the supplier's was wrong
    number = Finding(
        code="FIELD_MISSING", severity="error", message="n", evidence={"missing": "number"}
    )
    both = Finding(
        code="FIELD_MISSING", severity="error", message="nb", evidence={"missing": "number, date"}
    )
    assert same_problem(number, both)
    assert not same_problem(number, supplier)


def test_every_judged_finding_is_written_to_the_csv() -> None:
    rows = [Row("I1", "GSTIN_INVALID", "misread", "misread", gated=True, message="buyer GSTIN")]
    lines = to_csv({"rows": rows}).splitlines()
    assert lines == [
        "invoice_id,code,truth,verdict,gated,message",
        "I1,GSTIN_INVALID,misread,misread,True,buyer GSTIN",
    ]


def test_a_near_duplicate_rests_on_line_items_so_agreeing_headers_are_not_enough() -> None:
    near = Finding(
        code="DUPLICATE",
        severity="warn",
        message="Same items, quantities, prices and total as invoice X",
        evidence={"first": "INV9", "first_number": "AT/0001", "days": "3"},
        source="matcher",
    )
    reader = FakeReader(
        {"supplier_gstin": SUPPLIER, "invoice_number": "AT/0007", "total": "5,90,000.00"}
    )
    (v,) = verdicts(ocr(), reader, near)
    assert v is not None and v.label == "unsure"
    assert "line items" in v.reason
