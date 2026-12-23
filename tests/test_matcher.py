"""The deterministic matcher: one small hand-built case per rule, order independence,
no row used twice, and zero wrong decisions on the development batches.

The held-out batch is never loaded here: it is kept for the final evaluation.
"""

from collections import Counter
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from builders import (
    AS_OF,
    BAD_CHECKSUM_GSTIN,
    DAY,
    OTHER_VALID_GSTIN,
    TAXABLE,
    V_IN,
    V_OUT,
    batch,
    filing,
    heads_for,
    invoice,
    payout,
    row,
)
from hypothesis import given, settings
from hypothesis import strategies as st

from invoiceguard.config import load_rate_table, load_settings, load_state_codes
from invoiceguard.data_gen.files import BatchData, load_batch
from invoiceguard.data_gen.generate import generate_dataset
from invoiceguard.data_gen.truth import load_labels
from invoiceguard.domain import (
    Gstr2bRow,
    InvoiceStatus,
    PurchaseInvoice,
    rupees,
)
from invoiceguard.matcher import BatchMatch, Reason, match_batch
from invoiceguard.settings import MatcherSettings

S = InvoiceStatus
R = Reason
STATE_CODES = load_state_codes()
CFG = MatcherSettings(amount_tolerance=10, date_tolerance_days=3, top_k_candidates=5)


def run(data: BatchData, cfg: MatcherSettings = CFG) -> BatchMatch:
    return match_batch(data, cfg, STATE_CODES)


CGST, SGST, _ = heads_for(V_IN, TAXABLE)
FULL_TOTAL = invoice("I1", "INV-1").total_paise

# (register, rows, extra batch kwargs, invoice to check, status, reasons, claimed rows)
# fmt: off
RULES: list[Any] = [
    pytest.param(
        [invoice("I1", "INV-1")], [row("R1", "INV-1")], {},
        "I1", S.MATCHED, (R.EXACT,), ("R1",), id="exact",
    ),
    pytest.param(
        [invoice("I1", "inv/0042")], [row("R1", "INV-42")], {},
        "I1", S.MATCHED, (R.NUMBER_NORMALISED,), ("R1",), id="number-normalised",
    ),
    pytest.param(
        [invoice("I1", "INV-1")],
        [row("R1", "INV-1", taxable=TAXABLE + rupees(5), heads=(CGST + 45, SGST + 45, 0),
             day=DAY + timedelta(days=2))],
        {}, "I1", S.MATCHED, (R.WITHIN_TOLERANCE,), ("R1",), id="within-tolerance",
    ),
    pytest.param(
        [invoice("I1", "INV-1"), invoice("I2", "INV/001")], [row("R1", "INV-1")], {},
        "I2", S.DUPLICATE, (R.DUPLICATE_IN_BOOKS,), (), id="duplicate-in-books",
    ),
    pytest.param(
        [invoice("I1", "INV-1")], [row("R1", "INV-1")], {"payouts": [payout(FULL_TOTAL)]},
        "I1", S.DUPLICATE, (R.ALREADY_PAID,), (), id="already-paid",
    ),
    pytest.param(
        [invoice("I1", "INV-1")], [row("R1", "INV-1")], {"payouts": [payout(FULL_TOTAL - 1)]},
        "I1", S.MATCHED, (R.EXACT,), ("R1",), id="part-paid-is-not-a-duplicate",
    ),
    pytest.param(
        [invoice("I1", "INV-1", gstin=BAD_CHECKSUM_GSTIN)], [row("R1", "INV-1")], {},
        "I1", S.WRONG_GSTIN, (R.GSTIN_CHECKSUM_FAILS,), ("R1",), id="gstin-checksum",
    ),
    pytest.param(
        [invoice("I1", "INV-1", gstin=OTHER_VALID_GSTIN)], [row("R1", "INV-1")], {},
        "I1", S.WRONG_GSTIN, (R.GSTIN_NOT_VENDORS,), ("R1",), id="gstin-not-vendors",
    ),
    pytest.param(
        [invoice("I1", "INV-1")], [], {},
        "I1", S.NOT_IN_2B, (R.NO_ROW_FOR_SUPPLIER,), (), id="not-in-2b",
    ),
    pytest.param(
        [invoice("I1", "INV-1")], [row("R1", "INV-1", V_OUT)], {},
        "I1", S.NOT_IN_2B, (R.NO_ROW_FOR_SUPPLIER,), (), id="other-suppliers-row-doesnt-count",
    ),
    pytest.param(
        [invoice("I1", "INV-1")], [row("R1", "INV-7")], {},
        "I1", S.UNRESOLVED, (R.NUMBER_NOT_FOUND,), (), id="number-not-found",
    ),
    pytest.param(
        [invoice("I1", "INV-1")], [row("R1", "INV-1"), row("R2", "INV/1")], {},
        "I1", S.UNRESOLVED, (R.NUMBER_NOT_FOUND,), (), id="two-rows-same-number",
    ),
    pytest.param(
        [invoice("I1", "INV-1")], [row("R1", "INV-1", heads=(CGST - 5000, SGST - 5000, 0))], {},
        "I1", S.TAX_MISMATCH, (R.TAX_SHORT_IN_2B,), ("R1",), id="tax-short-in-2b",
    ),
    pytest.param(
        [invoice("I1", "INV-1")], [row("R1", "INV-1", heads=(CGST + 5000, SGST + 5000, 0))], {},
        "I1", S.UNRESOLVED, (R.TAX_HIGHER_IN_2B,), ("R1",), id="tax-higher-in-2b",
    ),
    pytest.param(
        [invoice("I1", "INV-1")],
        [row("R1", "INV-1", taxable=TAXABLE + rupees(500), heads=(CGST, SGST, 0))], {},
        "I1", S.UNRESOLVED, (R.TAXABLE_DIFFERS,), ("R1",), id="taxable-differs",
    ),
    pytest.param(
        [invoice("I1", "INV-1")], [row("R1", "INV-1", day=DAY + timedelta(days=10))], {},
        "I1", S.UNRESOLVED, (R.DATE_DIFFERS,), ("R1",), id="date-differs",
    ),
    pytest.param(
        [invoice("I1", "INV-1", heads=(0, 0, CGST + SGST))], [row("R1", "INV-1")], {},
        "I1", S.UNRESOLVED, (R.TAX_HEADS_WRONG,), ("R1",), id="igst-within-one-state",
    ),
    pytest.param(
        [invoice("I1", "INV-1", V_OUT, heads=(CGST, SGST, 0))], [row("R1", "INV-1", V_OUT)], {},
        "I1", S.UNRESOLVED, (R.TAX_HEADS_WRONG,), ("R1",), id="cgst-between-states",
    ),
    pytest.param(
        [invoice("I1", "INV-1")],
        [row("R1", "INV-1"), row("C1", "CN-1", taxable=rupees(1000), credit_note_for="INV-1")],
        {}, "I1", S.CREDIT_NOTE, (R.CREDIT_NOTE_AGAINST,), ("R1", "C1"), id="credit-note",
    ),
    pytest.param(
        [invoice("I1", "INV-1")], [row("R1", "INV-1")],
        {"filings": [filing(V_IN, None), filing(V_OUT)]},
        "I1", S.SUPPLIER_3B_NOT_FILED, (R.GSTR3B_NOT_FILED,), ("R1",), id="3b-not-filed",
    ),
    pytest.param(
        [invoice("I1", "INV-1")], [row("R1", "INV-1")],
        {"filings": [filing(V_IN, AS_OF + timedelta(days=1)), filing(V_OUT)]},
        "I1", S.SUPPLIER_3B_NOT_FILED, (R.GSTR3B_NOT_FILED,), ("R1",), id="3b-filed-after-run",
    ),
    pytest.param(
        [invoice("I1", "INV-1")], [row("R1", "INV-1")], {"filings": [filing(V_OUT)]},
        "I1", S.SUPPLIER_3B_NOT_FILED, (R.GSTR3B_NOT_FILED,), ("R1",), id="no-filing-record",
    ),
    pytest.param(
        [invoice("I1", "INV-1")], [row("R1", "INV-1", heads=(CGST - 5000, SGST - 5000, 0))],
        {"filings": [filing(V_IN, None), filing(V_OUT)]},
        "I1", S.SUPPLIER_3B_NOT_FILED, (R.GSTR3B_NOT_FILED,), ("R1",), id="3b-beats-tax-short",
    ),
]
# fmt: on


@pytest.mark.parametrize(
    ("register", "rows", "extra", "invoice_id", "status", "reasons", "row_ids"), RULES
)
def test_each_rule(
    register: list[PurchaseInvoice],
    rows: list[Gstr2bRow],
    extra: dict[str, Any],
    invoice_id: str,
    status: InvoiceStatus,
    reasons: tuple[Reason, ...],
    row_ids: tuple[str, ...],
) -> None:
    result = run(batch(register, rows, **extra)).result_for(invoice_id)
    assert result.status is status
    assert result.reasons == reasons
    assert result.row_ids == row_ids


def test_duplicate_points_at_the_first_booking_and_the_original_still_matches() -> None:
    out = run(batch([invoice("I2", "INV-1"), invoice("I1", "INV-1")], [row("R1", "INV-1")]))
    assert out.result_for("I1").status is S.MATCHED
    assert out.result_for("I2").related == "I1"


def test_already_paid_names_the_payouts() -> None:
    data = batch([invoice("I1", "INV-1")], [row("R1", "INV-1")], payouts=[payout(FULL_TOTAL)])
    assert run(data).result_for("I1").related == "P1"
    assert run(data).unclaimed_row_ids == ("R1",)


def test_gaps_are_2b_minus_books() -> None:
    rows = [row("R1", "INV-1", heads=(CGST - 5000, SGST - 5000, 0))]
    result = run(batch([invoice("I1", "INV-1")], rows)).result_for("I1")
    assert (result.taxable_gap_paise, result.tax_gap_paise) == (0, -10_000)


def test_tolerance_edge_is_inclusive() -> None:
    tol = rupees(CFG.amount_tolerance)
    at_edge = [row("R1", "INV-1", taxable=TAXABLE + tol, heads=(CGST, SGST, 0))]
    past_edge = [row("R1", "INV-1", taxable=TAXABLE + tol + 1, heads=(CGST, SGST, 0))]
    assert run(batch([invoice("I1", "INV-1")], at_edge)).result_for("I1").status is S.MATCHED
    over = run(batch([invoice("I1", "INV-1")], past_edge)).result_for("I1")
    assert over.status is S.UNRESOLVED


def test_exact_matches_claim_rows_before_typos_are_judged() -> None:
    # I1's number is a typo; I2 is an exact match for the only row. I2 must get it,
    # and I1 then has nothing open from that supplier, so it is NOT_IN_2B.
    out = run(batch([invoice("I1", "INV-9"), invoice("I2", "INV-10")], [row("R1", "INV-10")]))
    assert out.result_for("I2").status is S.MATCHED
    assert out.result_for("I1").status is S.NOT_IN_2B


def test_candidates_put_same_amounts_first_and_respect_top_k() -> None:
    rows = [
        row("R1", "INV-555", taxable=rupees(77)),
        row("R2", "INV-1OO"),  # letter O for zero: the real one
        row("R3", "INV-100", V_OUT),  # another supplier: never a candidate
    ]
    result = run(batch([invoice("I1", "INV-100")], rows)).result_for("I1")
    assert result.status is S.UNRESOLVED
    assert [c.row_id for c in result.candidates] == ["R2", "R1"]
    assert result.candidates[0].same_amounts
    assert not result.candidates[1].same_amounts
    narrow = CFG.model_copy(update={"top_k_candidates": 1})
    assert (
        len(run(batch([invoice("I1", "INV-100")], rows), narrow).result_for("I1").candidates) == 1
    )


def test_only_unresolved_results_carry_candidates() -> None:
    out = run(batch([invoice("I1", "INV-1")], [row("R1", "INV-1"), row("R2", "INV-2")]))
    assert out.result_for("I1").candidates == ()
    assert out.unclaimed_row_ids == ("R2",)


# --- order independence and row accounting, on a mixed hand-built batch -----------

MIXED_REGISTER = [
    invoice("I01", "INV-1"),
    invoice("I02", "inv/002"),
    invoice("I03", "INV-001"),  # booked twice
    invoice("I04", "INV-4"),  # typo: the row says INV-44
    invoice("I05", "INV-5"),  # has a credit note
    invoice("I06", "INV-6", V_OUT),
    invoice("I07", "INV-7", gstin=BAD_CHECKSUM_GSTIN),
    invoice("I08", "INV-8", V_OUT),  # nothing in 2B
    invoice("I09", "INV-9"),  # two rows carry this number
]
MIXED_ROWS = [
    row("R01", "INV-1"),
    row("R02", "INV-2"),
    row("R04", "INV-44"),
    row("R05", "INV-5"),
    row("C05", "CN-5", taxable=rupees(100), credit_note_for="INV-5"),
    row("R06", "INV-6", V_OUT, heads=(0, 0, heads_for(V_OUT, TAXABLE)[2] - 5000)),
    row("R07", "INV-7"),
    row("R09A", "INV-9"),
    row("R09B", "INV/09"),
    row("X99", "INV-99", V_OUT, taxable=rupees(1)),  # in 2B, not in the books
]


def _check_rows_claimed_once(data: BatchData, out: BatchMatch) -> None:
    claimed = [r for res in out.results for r in res.row_ids]
    assert len(claimed) == len(set(claimed)), Counter(claimed).most_common(3)
    assert not set(claimed) & set(out.unclaimed_row_ids)
    assert set(claimed) | set(out.unclaimed_row_ids) == {r.row_id for r in data.gstr2b}
    assert {r.invoice_id for r in out.results} == {i.invoice_id for i in data.register}


def test_mixed_batch_statuses() -> None:
    data = batch(MIXED_REGISTER, MIXED_ROWS)
    out = run(data)
    assert {r.invoice_id: r.status for r in out.results} == {
        "I01": S.MATCHED,
        "I02": S.MATCHED,
        "I03": S.DUPLICATE,
        "I04": S.UNRESOLVED,
        "I05": S.CREDIT_NOTE,
        "I06": S.TAX_MISMATCH,
        "I07": S.WRONG_GSTIN,
        "I08": S.UNRESOLVED,  # V2 still has X99 open, so it may be a typo
        "I09": S.UNRESOLVED,
    }
    _check_rows_claimed_once(data, out)


@settings(max_examples=50, deadline=None)
@given(st.permutations(MIXED_REGISTER), st.permutations(MIXED_ROWS))
def test_result_does_not_depend_on_file_order(
    register: list[PurchaseInvoice], rows: list[Gstr2bRow]
) -> None:
    assert run(batch(register, rows)) == run(batch(MIXED_REGISTER, MIXED_ROWS))


# --- the development batches against their right answers --------------------------

DATA_CFG = load_settings().data_gen
DEV_BATCHES = [b for b in range(1, len(DATA_CFG.periods) + 1) if b != DATA_CFG.heldout_batch]


@pytest.fixture(scope="module")
def dataset(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("dataset")
    generate_dataset(DATA_CFG, load_rate_table(), out)
    return out


@pytest.mark.parametrize("batch_no", DEV_BATCHES)
def test_no_wrong_decision_on_a_dev_batch(dataset: Path, batch_no: int) -> None:
    data = load_batch(dataset, batch_no)
    assert not data.info.heldout
    out = match_batch(data, load_settings().matcher, STATE_CODES)
    labels = {label.invoice_id: label for label in load_labels(dataset, batch_no)}
    wrong = []
    out_of_reach = []
    for result in out.results:
        label = labels[result.invoice_id]
        if result.status is S.UNRESOLVED:
            # The resolver may only pick from these, so the true rows must be among them.
            reachable = set(result.row_ids) | {c.row_id for c in result.candidates}
            if not set(label.true_row_ids) <= reachable:
                out_of_reach.append(result.invoice_id)
            continue
        if result.status != label.correct_status or set(result.row_ids) != set(label.true_row_ids):
            wrong.append((result.invoice_id, result.status, label.correct_status))
    assert wrong == []
    assert out_of_reach == []
    _check_rows_claimed_once(data, out)
    # The rules must settle most of the batch, or the resolver is doing the matcher's job.
    assert out.by_status()[S.UNRESOLVED] < len(out.results) * 0.15


@pytest.mark.parametrize("problem", ["3B not filed", "tax short in 2B"])
def test_a_credit_note_is_noticed_even_with_another_problem(problem: str) -> None:
    filed = None if problem == "3B not filed" else AS_OF - timedelta(days=5)
    heads = (CGST - rupees(100), SGST - rupees(100), 0) if problem == "tax short in 2B" else None
    rows = [
        row("R1", "INV-1", heads=heads),
        row("R2", "CN-1", taxable=rupees(4_000), credit_note_for="INV-1"),
    ]
    data = batch([invoice("I1", "INV-1")], rows, filings=[filing(V_IN, filed)])
    result = run(data).results[0]
    assert result.status is S.CREDIT_NOTE and result.row_ids == ("R1", "R2")
    other = R.GSTR3B_NOT_FILED if problem == "3B not filed" else R.TAX_SHORT_IN_2B
    assert result.reasons == (R.CREDIT_NOTE_AGAINST, other)  # the person sees both


def test_a_credit_note_for_an_invoice_missing_from_2b_goes_to_a_person() -> None:
    note = row("R2", "CN-1", taxable=rupees(4_000), credit_note_for="INV-1")
    result = run(batch([invoice("I1", "INV-1")], [note])).results[0]
    assert result.status is S.CREDIT_NOTE and result.row_ids == ("R2",)
    assert result.reasons == (R.CREDIT_NOTE_AGAINST, R.NO_ROW_FOR_SUPPLIER)
