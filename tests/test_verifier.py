"""The verifier: one passing and one failing case per code, plus property tests.

Each test starts from a proposal that passes every check and breaks one thing,
so a failure points at exactly one check.
"""

from datetime import timedelta
from typing import Any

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
from hypothesis import given
from hypothesis import strategies as st

from invoiceguard.agent.proposal import ResolverProposal
from invoiceguard.config import load_rate_table, load_state_codes
from invoiceguard.data_gen.files import BatchData
from invoiceguard.domain import InvoiceStatus, PurchaseInvoice, format_rupees, rupees
from invoiceguard.verifier import Context, Verification, verify
from invoiceguard.verifier.checks import (
    ALL_CODES,
    V_CONFIDENCE,
    V_EVIDENCE,
    V_FACTS,
    V_GSTIN_CHECKSUM,
    V_GSTIN_VENDOR,
    V_NUMBER,
    V_RATE,
    V_ROW_USED,
    V_SCHEMA,
    V_SPLIT,
    V_TOTALS,
    V_UNKNOWN_ROW,
    check_row_used,
    check_unknown_row,
)

RATES = load_rate_table()
STATES = load_state_codes()
TOL = rupees(10)
INV = invoice("i1", "INV-1")
TAX = INV.tax_paise


def ctx_for(data: BatchData, min_confidence: float = 0.7) -> Context:
    return Context(data, RATES, STATES, TOL, min_confidence, 0.6, 3)


def evidence(
    row_id: str = "r1", field: str = "TAXABLE", inv_value: str = "", row_value: str = ""
) -> dict[str, str]:
    values = {
        "TAXABLE": format_rupees(TAXABLE),
        "TAX": format_rupees(TAX),
        "INVOICE_NUMBER": "INV-1",
        "INVOICE_DATE": DAY.isoformat(),
        "SUPPLIER_GSTIN": V_IN.gstin,
    }
    return {
        "field": field,
        "invoice_value": inv_value or values.get(field, ""),
        "row_id": row_id,
        "row_value": row_value or values.get(field, ""),
    }


def proposal(**changes: Any) -> ResolverProposal:
    body: dict[str, Any] = {
        "invoice_id": "i1",
        "proposed_status": "MATCHED",
        "matched_row_ids": ["r1"],
        "evidence": [evidence()],
        "reason_code": "EXACT_AGREEMENT",
        "confidence": 0.95,
    }
    body.update(changes)
    return ResolverProposal.model_validate(body)


def run(
    p: ResolverProposal | None,
    data: BatchData | None = None,
    inv: PurchaseInvoice = INV,
    offered: tuple[str, ...] = ("r1", "r2", "r3"),
    claimed: tuple[str, ...] = (),
    min_confidence: float = 0.7,
) -> Verification:
    data = data or batch([inv], [row("r1", "INV-1")])
    return verify(ctx_for(data, min_confidence), inv, p, set(offered), set(claimed), "bad json")


def failed(v: Verification) -> set[str]:
    return set(v.failed_codes)


# --- the happy path -----------------------------------------------------------


def test_a_true_match_passes_every_check() -> None:
    v = run(proposal())
    assert v.passed and v.final_status is InvoiceStatus.MATCHED
    ran = {c.code for c in v.checks}
    assert ran == set(ALL_CODES)  # every check applies to a single-row match


def test_cannot_decide_runs_no_content_checks_and_escalates() -> None:
    v = run(proposal(proposed_status="CANNOT_DECIDE", matched_row_ids=[], evidence=[]))
    assert v.passed and [c.code for c in v.checks] == [V_SCHEMA]
    assert v.final_status is InvoiceStatus.UNRESOLVED


# --- one fail per code ------------------------------------------------------------


def test_v_schema_no_proposal_fails_with_the_resolver_reason() -> None:
    v = run(None)
    assert failed(v) == {V_SCHEMA} and "bad json" in v.checks[0].detail
    assert v.final_status is InvoiceStatus.UNRESOLVED


def test_v_unknown_row_a_row_not_shown_fails() -> None:
    data = batch([INV], [row("r1", "INV-1"), row("r7", "INV-1")])
    v = run(proposal(matched_row_ids=["r7"], evidence=[evidence("r7")]), data, offered=("r1",))
    assert V_UNKNOWN_ROW in failed(v)


def test_v_unknown_row_also_covers_rows_quoted_as_evidence() -> None:
    v = run(proposal(evidence=[evidence(), evidence("r9")]), offered=("r1",))
    assert V_UNKNOWN_ROW in failed(v)


def test_v_row_used_a_row_already_matched_fails() -> None:
    assert failed(run(proposal(), claimed=("r1",))) == {V_ROW_USED}


def test_v_row_used_a_row_named_twice_fails() -> None:
    assert V_ROW_USED in failed(run(proposal(matched_row_ids=["r1", "r1"])))


def test_v_evidence_a_made_up_row_value_fails() -> None:
    fake = evidence(row_value=format_rupees(TAXABLE + rupees(500)))
    v = run(proposal(evidence=[fake]))
    assert failed(v) == {V_EVIDENCE} and "row value" in v.checks[3].detail


def test_v_evidence_a_made_up_invoice_value_fails() -> None:
    assert failed(
        run(proposal(evidence=[evidence(field="INVOICE_NUMBER", inv_value="INV-9")]))
    ) == {V_EVIDENCE}


def test_v_evidence_needs_at_least_one_quote_about_the_matched_row() -> None:
    assert failed(run(proposal(evidence=[]))) == {V_EVIDENCE}


def test_v_evidence_accepts_every_true_field_and_format() -> None:
    quotes = [
        evidence(field="INVOICE_NUMBER", inv_value="inv-1 ", row_value="INV-1"),
        evidence(field="INVOICE_DATE"),
        evidence(field="TAXABLE", inv_value="10000.00", row_value="₹10,000.00"),
        evidence(field="TAX"),
        evidence(
            field="TAX",
            inv_value=format_rupees(INV.cgst_paise),
            row_value=format_rupees(INV.sgst_paise),
        ),
        evidence(field="SUPPLIER_GSTIN"),
    ]
    assert run(proposal(evidence=quotes)).passed


def test_v_evidence_filing_and_payout_quotes_are_checked_too() -> None:
    filed = AS_OF - timedelta(days=5)
    data = batch([INV], [row("r1", "INV-1")], payouts=[payout(rupees(100), "INV-1")])
    good = [
        evidence(),
        evidence("", "GSTR3B_FILED_ON", inv_value=V_IN.gstin, row_value=filed.isoformat()),
        evidence("", "PRIOR_PAYOUT", inv_value="INV-1", row_value="P1"),
    ]
    assert run(proposal(evidence=good), data).passed
    bad_date = evidence("", "GSTR3B_FILED_ON", row_value=(filed - timedelta(days=1)).isoformat())
    bad_payout = evidence("", "PRIOR_PAYOUT", row_value="P99")
    assert failed(run(proposal(evidence=[evidence(), bad_date]), data)) == {V_EVIDENCE}
    assert failed(run(proposal(evidence=[evidence(), bad_payout]), data)) == {V_EVIDENCE}


def test_v_gstin_checksum_a_bad_invoice_gstin_fails() -> None:
    inv = invoice("i1", "INV-1", gstin=BAD_CHECKSUM_GSTIN)
    data = batch([inv], [row("r1", "INV-1")])
    assert V_GSTIN_CHECKSUM in failed(run(proposal(), data, inv))


def test_v_gstin_vendor_a_valid_gstin_of_someone_else_fails() -> None:
    inv = invoice("i1", "INV-1", gstin=OTHER_VALID_GSTIN)
    data = batch([inv], [row("r1", "INV-1")])
    quote = evidence(field="TAXABLE")
    v = run(proposal(evidence=[quote]), data, inv)
    assert failed(v) == {V_GSTIN_VENDOR}


def test_v_gstin_vendor_a_row_from_another_supplier_fails() -> None:
    data = batch([INV], [row("r1", "INV-1", V_OUT)])
    assert V_GSTIN_VENDOR in failed(run(proposal(), data))


def test_v_totals_a_row_with_another_amount_fails() -> None:
    other = TAXABLE + rupees(800)
    data = batch([INV], [row("r1", "INV-1", taxable=other)])
    quote = evidence(row_value=format_rupees(other))
    assert V_TOTALS in failed(run(proposal(evidence=[quote]), data))


def test_v_totals_split_rows_must_add_up() -> None:
    half = TAXABLE // 2
    rows = [row("r1", "INV-1", taxable=half), row("r2", "INV-1A", taxable=half)]
    quotes = [
        evidence("r1", row_value=format_rupees(half)),
        evidence("r2", row_value=format_rupees(half)),
    ]
    split = proposal(proposed_status="SPLIT_MATCH", matched_row_ids=["r1", "r2"], evidence=quotes)
    assert run(split, batch([INV], rows)).passed
    short = [row("r1", "INV-1", taxable=half), row("r2", "INV-1A", taxable=half - rupees(900))]
    assert V_TOTALS in failed(run(split, batch([INV], short)))
    one = proposal(proposed_status="SPLIT_MATCH")
    assert V_TOTALS in failed(run(one))


def test_v_totals_tax_mismatch_needs_a_real_shortfall() -> None:
    p = proposal(proposed_status="TAX_MISMATCH", reason_code="TAX_SHORT_IN_2B")
    assert V_TOTALS in failed(run(p))  # the row carries all the tax
    short = (heads_for(V_IN, TAXABLE)[0] - rupees(300),) * 2 + (0,)
    data = batch([INV], [row("r1", "INV-1", heads=short)])
    assert run(p, data).passed


def test_v_totals_not_in_2b_names_no_rows() -> None:
    quote = evidence("r5", row_value=format_rupees(rupees(3)))
    p = proposal(
        proposed_status="NOT_IN_2B",
        matched_row_ids=["r5"],
        evidence=[quote],
        reason_code="NO_ROW_FOUND",
    )
    data = batch([INV], [row("r5", "Z-77", taxable=rupees(3))])
    assert V_TOTALS in failed(run(p, data, offered=("r5",)))


def test_v_unknown_row_a_row_that_does_not_exist_fails_even_if_listed() -> None:
    data = batch([INV], [row("r1", "INV-1")])
    p = proposal(matched_row_ids=["r404"], evidence=[evidence("r404")])
    assert V_UNKNOWN_ROW in failed(run(p, data, offered=("r1", "r404")))


def test_v_totals_credit_note_rows_must_reference_this_invoice() -> None:
    rows = [row("r1", "INV-1"), row("r2", "CN-1", taxable=rupees(100), credit_note_for="INV-1")]
    p = proposal(
        proposed_status="CREDIT_NOTE_MATCH",
        matched_row_ids=["r1", "r2"],
        reason_code="CREDIT_NOTE_REFERENCES_INVOICE",
    )
    assert run(p, batch([INV], rows)).passed
    other = [row("r1", "INV-1"), row("r2", "CN-1", taxable=rupees(100), credit_note_for="INV-77")]
    assert V_TOTALS in failed(run(p, batch([INV], other)))


def test_v_rate_a_row_taxed_at_another_rate_fails() -> None:
    five_pct = (rupees(250), rupees(250), 0)  # 5% of ₹10,000, not 18%
    inv = invoice("i1", "INV-1", heads=five_pct)
    data = batch([inv], [row("r1", "INV-1", heads=five_pct)])
    assert failed(run(proposal(), data, inv)) == {V_RATE}


def test_v_split_igst_within_one_state_fails() -> None:
    igst = (0, 0, heads_for(V_IN, TAXABLE)[0] * 2)
    inv = invoice("i1", "INV-1", heads=igst)
    data = batch([inv], [row("r1", "INV-1", heads=igst)])
    assert failed(run(proposal(), data, inv)) == {V_SPLIT}


def test_v_number_another_booked_invoices_row_fails() -> None:
    other = invoice("i2", "INV-2")
    data = batch([INV, other], [row("r1", "INV-1"), row("r2", "INV-2")])
    p = proposal(matched_row_ids=["r2"], evidence=[evidence("r2")])
    v = run(p, data, offered=("r1", "r2"))
    assert failed(v) == {V_NUMBER} and "booked invoice i2" in str(v.checks)


def test_v_number_a_likely_typo_passes_and_a_stranger_fails() -> None:
    typo = batch([INV], [row("r1", "INV-I")])  # letter for a digit, same day
    assert run(proposal(), typo).passed
    far = batch([INV], [row("r1", "INV-1", day=DAY + timedelta(days=9))])
    assert run(proposal(evidence=[evidence()]), far).passed  # same number: dates don't matter
    stranger = batch([INV], [row("r1", "QQ-88")])
    assert failed(run(proposal(), stranger)) == {V_NUMBER}


def test_v_number_a_same_price_delivery_days_apart_is_not_a_typo() -> None:
    """The final test's one wrong release: same price, one digit off, three days later."""
    inv = invoice("i1", "PSP00202")
    data = batch([inv], [row("r1", "PSP00212", day=DAY + timedelta(days=3))])
    assert failed(run(proposal(), data, inv)) == {V_NUMBER}
    typo = batch([inv], [row("r1", "PSP00212")])  # the same day: a likely typo
    assert run(proposal(), typo, inv).passed


def test_v_number_two_same_day_lookalikes_go_to_a_person() -> None:
    inv = invoice("i1", "PSP00202")
    rows = [row("r1", "PSP00212"), row("r2", "PSP00203")]
    assert failed(run(proposal(), batch([inv], rows), inv)) == {V_NUMBER}
    booked = batch([inv, invoice("i2", "PSP00203")], rows)
    assert run(proposal(), booked, inv).passed  # the other row belongs to a booked invoice


def test_v_facts_a_credit_note_against_the_invoice_stops_every_release() -> None:
    note = row("r2", "CN-1", taxable=rupees(4_000), credit_note_for="INV-1")
    paid_row = row("r1", "INV-1")
    not_filed = [filing(V_IN, gstr3b_on=None), filing(V_OUT)]
    assert failed(run(proposal(), batch([INV], [paid_row, note]))) == {V_FACTS}
    p = proposal(proposed_status="SUPPLIER_3B_NOT_FILED", reason_code="GSTR3B_MISSING")
    assert failed(run(p, batch([INV], [paid_row, note], filings=not_filed))) == {V_FACTS}
    p = proposal(
        proposed_status="NOT_IN_2B", matched_row_ids=[], evidence=[], reason_code="NO_ROW_FOUND"
    )
    assert failed(run(p, batch([INV], [note]))) == {V_FACTS}


def test_v_facts_finds_a_credit_note_under_the_matched_rows_number() -> None:
    rows = [row("r1", "INV-I"), row("r2", "CN-1", taxable=rupees(4_000), credit_note_for="INV-I")]
    assert failed(run(proposal(), batch([INV], rows))) == {V_FACTS}


def test_v_facts_matched_needs_gstr3b_filed() -> None:
    data = batch([INV], [row("r1", "INV-1")], filings=[filing(V_IN, gstr3b_on=None), filing(V_OUT)])
    assert failed(run(proposal(), data)) == {V_FACTS}


def test_v_facts_3b_not_filed_must_be_true() -> None:
    p = proposal(proposed_status="SUPPLIER_3B_NOT_FILED", reason_code="GSTR3B_MISSING")
    assert failed(run(p)) == {V_FACTS}
    data = batch([INV], [row("r1", "INV-1")], filings=[filing(V_IN, gstr3b_on=None), filing(V_OUT)])
    assert run(p, data).passed


def test_v_facts_not_in_2b_is_refused_when_2b_has_the_number_or_a_lookalike() -> None:
    p = proposal(
        proposed_status="NOT_IN_2B", matched_row_ids=[], evidence=[], reason_code="NO_ROW_FOUND"
    )
    assert failed(run(p)) == {V_FACTS}  # 2B has INV-1
    lookalike = batch([INV], [row("r1", "INV-I")])
    assert failed(run(p, lookalike)) == {V_FACTS}
    unrelated = batch([INV], [row("r1", "QQ-88", taxable=rupees(77))])
    assert run(p, unrelated).passed
    claimed = batch([INV], [row("r1", "INV-I")])
    assert run(p, claimed, claimed=("r1",)).passed  # another invoice owns that row


def test_v_facts_duplicate_must_be_booked_before_or_paid() -> None:
    p = proposal(
        proposed_status="DUPLICATE",
        matched_row_ids=[],
        evidence=[],
        reason_code="BOOKED_OR_PAID_BEFORE",
    )
    assert failed(run(p)) == {V_FACTS}
    later = invoice("i2", "INV-1")
    twice = batch([INV, later], [row("r1", "INV-1")])
    assert run(p.model_copy(update={"invoice_id": "i2"}), twice, later).passed
    paid = batch([INV], [row("r1", "INV-1")], payouts=[payout(INV.total_paise, "INV-1")])
    assert run(p, paid).passed


def test_v_facts_wrong_gstin_must_be_wrong() -> None:
    p = proposal(
        proposed_status="WRONG_GSTIN",
        matched_row_ids=[],
        evidence=[],
        reason_code="GSTIN_NOT_VENDORS",
    )
    assert failed(run(p)) == {V_FACTS}
    inv = invoice("i1", "INV-1", gstin=BAD_CHECKSUM_GSTIN)
    assert run(p, batch([inv], [row("r1", "INV-1")]), inv).passed


def test_v_confidence_below_the_threshold_fails_and_at_it_passes() -> None:
    assert failed(run(proposal(confidence=0.69))) == {V_CONFIDENCE}
    assert run(proposal(confidence=0.7)).passed


def test_every_failed_code_is_reported_not_just_the_first() -> None:
    v = run(proposal(confidence=0.1), claimed=("r1",))
    assert failed(v) == {V_ROW_USED, V_CONFIDENCE}


# --- property tests ----------------------------------------------------------------

ROW_IDS = st.lists(st.sampled_from([f"r{n}" for n in range(8)]), max_size=5)


@given(named=ROW_IDS, offered=st.sets(st.sampled_from([f"r{n}" for n in range(8)])))
def test_unknown_row_passes_exactly_when_every_row_was_shown(
    named: list[str], offered: set[str]
) -> None:
    p = proposal(matched_row_ids=named, evidence=[])
    assert check_unknown_row(p, offered).passed == set(named).issubset(offered)


@given(named=ROW_IDS, claimed=st.sets(st.sampled_from([f"r{n}" for n in range(8)])))
def test_row_used_never_passes_a_claimed_or_repeated_row(
    named: list[str], claimed: set[str]
) -> None:
    p = proposal(matched_row_ids=named, evidence=[])
    should_pass = not (set(named) & claimed) and len(set(named)) == len(named)
    assert check_row_used(p, claimed).passed == should_pass


@given(extra=st.integers(min_value=1, max_value=10_000_000))
def test_any_wrong_quoted_amount_is_caught(extra: int) -> None:
    fake = evidence(row_value=format_rupees(TAXABLE + extra))
    assert V_EVIDENCE in failed(run(proposal(evidence=[fake])))
