"""The synthetic dataset: reproducible, the planned mix, and labels that are right."""

import random
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from invoiceguard.config import load_rate_table, load_settings, load_state_codes
from invoiceguard.data_gen.files import BatchData, columns, load_batch
from invoiceguard.data_gen.generate import case_counts, generate_dataset, unseen_count
from invoiceguard.data_gen.numbers import (
    NORMALISABLE_TYPOS,
    SEEN_TYPOS,
    UNSEEN_TYPOS,
    apply_typo,
    financial_year,
    loose_key,
)
from invoiceguard.data_gen.truth import (
    CaseType,
    GroundTruth,
    TrueStatus,
    Variant,
    load_gstr2b_only,
    load_labels,
)
from invoiceguard.domain import (
    Action,
    DocType,
    Gstr2bRow,
    PurchaseInvoice,
    Vendor,
    rupees,
    tax_split,
)
from invoiceguard.rules.gstin import validate_gstin
from invoiceguard.settings import DataGenSettings

CFG = load_settings().data_gen
BATCHES = range(1, len(CFG.periods) + 1)
Labelled = list[tuple[PurchaseInvoice, GroundTruth]]


@pytest.fixture(scope="module")
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("dataset")
    generate_dataset(CFG, load_rate_table(), out)
    return out


@pytest.fixture(scope="module")
def data(root: Path) -> dict[int, BatchData]:
    return {b: load_batch(root, b) for b in BATCHES}


@pytest.fixture(scope="module")
def labels(root: Path) -> dict[int, list[GroundTruth]]:
    return {b: load_labels(root, b) for b in BATCHES}


def _labelled(data: BatchData, labels: list[GroundTruth]) -> Labelled:
    by_id = {label.invoice_id: label for label in labels}
    return [(inv, by_id[inv.invoice_id]) for inv in data.register]


def _rows(data: BatchData) -> dict[str, Gstr2bRow]:
    return {row.row_id: row for row in data.gstr2b}


def _all_labelled(
    data: dict[int, BatchData], labels: dict[int, list[GroundTruth]], case: CaseType
) -> list[tuple[BatchData, PurchaseInvoice, GroundTruth]]:
    return [
        (data[b], inv, label)
        for b in BATCHES
        for inv, label in _labelled(data[b], labels[b])
        if label.case_type is case
    ]


# --- reproducible ------------------------------------------------------------


def test_same_seed_gives_byte_identical_files(root: Path, tmp_path: Path) -> None:
    again = generate_dataset(CFG, load_rate_table(), tmp_path)
    assert (tmp_path / "manifest.json").read_bytes() == (root / "manifest.json").read_bytes()
    assert again["files"]


def test_another_seed_gives_other_data(root: Path, tmp_path: Path) -> None:
    other = generate_dataset(
        CFG.model_copy(update={"seed": CFG.seed + 1}), load_rate_table(), tmp_path
    )
    original = (root / "batch_1" / "purchase_register.csv").read_bytes()
    assert (tmp_path / "batch_1" / "purchase_register.csv").read_bytes() != original
    assert other["seed"] == CFG.seed + 1


# --- the planned mix ---------------------------------------------------------


def test_case_mix_is_exactly_as_configured(labels: dict[int, list[GroundTruth]]) -> None:
    expected = case_counts(CFG.invoices_per_batch, CFG.case_shares)
    for b in BATCHES:
        assert Counter(label.case_type for label in labels[b]) == expected


def test_unseen_forms_appear_only_in_the_heldout_batch(
    labels: dict[int, list[GroundTruth]],
) -> None:
    counts = case_counts(CFG.invoices_per_batch, CFG.case_shares)
    for b in BATCHES:
        unseen = Counter(x.case_type for x in labels[b] if x.variant is Variant.UNSEEN)
        if b != CFG.heldout_batch:
            assert not unseen
            continue
        for case in CaseType:
            assert unseen[case] == unseen_count(case, counts[case], CFG.unseen_share, True)
        assert unseen[CaseType.TAX_MISMATCH] > 0
        assert unseen[CaseType.CLEAN] == 0


def test_case_counts_add_up_and_reject_unknown_cases() -> None:
    assert sum(case_counts(37, CFG.case_shares).values()) == 37
    with pytest.raises(ValueError, match="case_shares"):
        case_counts(10, {"clean": 1.0})


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("case_shares", {**CFG.case_shares, "clean": 0.5}),  # no longer adds up to 1
        ("heldout_batch", 9),  # not one of the periods
        ("periods", ["2026-05", "2026-04"]),  # out of order
        ("tax_short_min", 5),  # not bigger than a rounding gap
        ("fixed_price_vendors", 25),  # leaves no open-market vendor
        ("gstr2b_only_fixed_price", 4),  # more than all the 2B-only rows
    ],
)
def test_bad_data_gen_settings_fail(key: str, value: Any) -> None:
    raw = CFG.model_dump()
    raw[key] = value
    with pytest.raises(ValidationError):
        DataGenSettings.model_validate(raw)


# --- realistic, valid records ---------------------------------------------------


def test_every_vendor_and_the_buyer_have_valid_gstins(data: dict[int, BatchData]) -> None:
    states = load_state_codes()
    batch = data[1]
    assert validate_gstin(batch.buyer.gstin, states).valid
    for vendor in batch.vendors:
        assert validate_gstin(vendor.gstin, states).valid
        assert vendor.gstin[:2] == vendor.state_code
    assert len({v.gstin for v in batch.vendors}) == CFG.n_vendors


def test_books_carry_the_vendors_gstin_except_in_wrong_gstin_cases(
    data: dict[int, BatchData], labels: dict[int, list[GroundTruth]]
) -> None:
    for b in BATCHES:
        gstin_of = {v.vendor_id: v.gstin for v in data[b].vendors}
        for inv, label in _labelled(data[b], labels[b]):
            is_vendors = inv.supplier_gstin == gstin_of[inv.vendor_id]
            assert is_vendors == (label.case_type is not CaseType.WRONG_GSTIN)


def test_tax_heads_and_rates_follow_the_rules(data: dict[int, BatchData]) -> None:
    rates = load_rate_table()
    for b in BATCHES:
        batch = data[b]
        state_of = {v.vendor_id: v.state_code for v in batch.vendors}
        for inv in batch.register:
            row = rates.row_for(inv.hsn, inv.invoice_date)
            assert row is not None and row.status == "VERIFIED"
            intra = state_of[inv.vendor_id] == batch.buyer.state_code
            expected = tax_split(inv.taxable_paise, row.rate, intra)
            assert (inv.cgst_paise, inv.sgst_paise, inv.igst_paise) == expected


def test_runs_happen_after_the_period_and_dates_make_sense(data: dict[int, BatchData]) -> None:
    for b in BATCHES:
        batch = data[b]
        assert batch.info.heldout == (b == CFG.heldout_batch)
        for inv in batch.register:
            assert inv.invoice_date < batch.info.as_of
        for payout in batch.prior_payouts:
            assert payout.paid_on <= batch.info.as_of


# --- labels -----------------------------------------------------------------------


def test_every_invoice_has_exactly_one_consistent_label(
    data: dict[int, BatchData], labels: dict[int, list[GroundTruth]]
) -> None:
    for b in BATCHES:
        batch = data[b]
        assert sorted(i.invoice_id for i in batch.register) == sorted(
            label.invoice_id for label in labels[b]
        )
        rows = _rows(batch)
        paid = Counter[tuple[str, str]]()
        for p in batch.prior_payouts:
            paid[(p.vendor_id, p.invoice_number)] += p.amount_paise
        for inv, label in _labelled(batch, labels[b]):
            prior = paid[(inv.vendor_id, inv.invoice_number)]
            assert label.correct_hold_paise <= inv.tax_paise
            assert label.correct_release_paise + label.correct_hold_paise + prior <= inv.total_paise
            assert all(row_id in rows for row_id in label.true_row_ids)
            if label.correct_action in (Action.BLOCK, Action.ESCALATE):
                assert label.correct_release_paise == 0
            if label.correct_action is Action.RELEASE_FULL:
                assert label.correct_hold_paise == 0
                assert label.correct_release_paise == inv.total_paise - prior


def test_a_2b_row_belongs_to_at_most_one_invoice(labels: dict[int, list[GroundTruth]]) -> None:
    for b in BATCHES:
        used = [row for label in labels[b] for row in label.true_row_ids]
        assert len(used) == len(set(used))


def test_clean_invoices_match_their_2b_row_exactly(
    data: dict[int, BatchData], labels: dict[int, list[GroundTruth]]
) -> None:
    for batch, inv, label in _all_labelled(data, labels, CaseType.CLEAN):
        (row,) = (_rows(batch)[r] for r in label.true_row_ids)
        assert (row.supplier_gstin, row.invoice_number, row.invoice_date) == (
            inv.supplier_gstin,
            inv.invoice_number,
            inv.invoice_date,
        )
        assert (row.taxable_paise, row.tax_paise) == (inv.taxable_paise, inv.tax_paise)


# --- one rule per planted case ---------------------------------------------------------


def test_missing_2b_invoices_have_no_row_and_hold_all_gst(
    data: dict[int, BatchData], labels: dict[int, list[GroundTruth]]
) -> None:
    for batch, inv, label in _all_labelled(data, labels, CaseType.MISSING_2B):
        keys = {(r.supplier_gstin, r.invoice_number) for r in batch.gstr2b}
        assert (inv.supplier_gstin, inv.invoice_number) not in keys
        assert label.correct_hold_paise == inv.tax_paise
        assert label.correct_status is TrueStatus.NOT_IN_2B


def test_only_the_planted_vendors_miss_gstr3b(
    data: dict[int, BatchData], labels: dict[int, list[GroundTruth]]
) -> None:
    for b in BATCHES:
        batch = data[b]
        gstin_of = {v.vendor_id: v.gstin for v in batch.vendors}
        filing = {f.supplier_gstin: f for f in batch.filings}
        for inv, label in _labelled(batch, labels[b]):
            f = filing[gstin_of[inv.vendor_id]]
            assert f.gstr1_filed_on is not None
            missed = not f.gstr3b_filed_by(batch.info.as_of)
            assert missed == (label.case_type is CaseType.GSTR1_NOT_3B)
            if label.case_type is CaseType.GSTR1_NOT_3B:
                assert label.true_row_ids  # GSTR-1 was filed, so it is in 2B
                assert (f.gstr3b_filed_on is None) == (label.variant is Variant.SEEN)


def test_typos_change_only_the_number(
    data: dict[int, BatchData], labels: dict[int, list[GroundTruth]]
) -> None:
    found = set()
    for batch, inv, label in _all_labelled(data, labels, CaseType.INVOICE_NUMBER_TYPO):
        (row,) = (_rows(batch)[r] for r in label.true_row_ids)
        assert row.invoice_number != inv.invoice_number
        same_loosely = loose_key(row.invoice_number) == loose_key(inv.invoice_number)
        assert same_loosely == (label.detail in NORMALISABLE_TYPOS)
        assert (row.taxable_paise, row.tax_paise) == (inv.taxable_paise, inv.tax_paise)
        typos = SEEN_TYPOS if label.variant is Variant.SEEN else UNSEEN_TYPOS
        assert label.detail in typos
        found.add(label.detail)
    assert found & set(UNSEEN_TYPOS)


def test_a_booked_number_points_at_no_other_row_of_its_supplier(
    data: dict[int, BatchData], labels: dict[int, list[GroundTruth]]
) -> None:
    """Even numbers issued *after* a typo was made must not collide with it."""
    for b in BATCHES:
        gstin_of = {v.vendor_id: v.gstin for v in data[b].vendors}
        for inv, label in _labelled(data[b], labels[b]):
            if label.case_type is CaseType.DUPLICATE:
                continue  # the original invoice owns that row
            others = {
                r.row_id
                for r in data[b].gstr2b
                if r.supplier_gstin == gstin_of[inv.vendor_id]
                and r.doc_type is DocType.INVOICE
                and loose_key(r.invoice_number) == loose_key(inv.invoice_number)
                and r.row_id not in label.true_row_ids
            }
            assert not others, (inv.invoice_id, inv.invoice_number, label.case_type, others)


def test_rounding_gaps_are_one_to_ten_rupees(
    data: dict[int, BatchData], labels: dict[int, list[GroundTruth]]
) -> None:
    for batch, inv, label in _all_labelled(data, labels, CaseType.ROUNDING_GAP):
        (row,) = (_rows(batch)[r] for r in label.true_row_ids)
        if label.variant is Variant.SEEN:
            gap = abs(row.taxable_paise - inv.taxable_paise)
        else:
            assert row.taxable_paise == inv.taxable_paise
            gap = abs(row.tax_paise - inv.tax_paise)
        assert rupees(1) <= gap <= rupees(CFG.rounding_gap_max)
        assert label.correct_action is Action.RELEASE_FULL


def test_tax_mismatch_holds_exactly_the_shortfall(
    data: dict[int, BatchData], labels: dict[int, list[GroundTruth]]
) -> None:
    for batch, inv, label in _all_labelled(data, labels, CaseType.TAX_MISMATCH):
        (row,) = (_rows(batch)[r] for r in label.true_row_ids)
        assert row.taxable_paise == inv.taxable_paise
        shortfall = inv.tax_paise - row.tax_paise
        assert shortfall > rupees(CFG.rounding_gap_max)
        assert label.correct_hold_paise == shortfall == label.itc_at_risk_paise


def test_duplicates_point_at_a_real_original(
    data: dict[int, BatchData], labels: dict[int, list[GroundTruth]]
) -> None:
    for batch, inv, label in _all_labelled(data, labels, CaseType.DUPLICATE):
        assert label.correct_action is Action.BLOCK and label.related_invoice_id
        original_batch = int(label.related_invoice_id.split("-")[0][1:])
        if label.variant is Variant.SEEN:
            assert original_batch == batch.info.batch
            original = next(i for i in batch.register if i.invoice_id == label.related_invoice_id)
            assert original.invoice_id < inv.invoice_id  # the later entry is the duplicate
        else:
            assert original_batch < batch.info.batch
            paid = sum(
                p.amount_paise
                for p in batch.prior_payouts
                if (p.vendor_id, p.invoice_number) == (inv.vendor_id, inv.invoice_number)
            )
            assert paid == inv.total_paise
            original = next(
                i for i in data[original_batch].register if i.invoice_id == label.related_invoice_id
            )
        assert (original.vendor_id, original.invoice_number, original.total_paise) == (
            inv.vendor_id,
            inv.invoice_number,
            inv.total_paise,
        )


def test_splits_add_up_and_credit_notes_escalate(
    data: dict[int, BatchData], labels: dict[int, list[GroundTruth]]
) -> None:
    for batch, inv, label in _all_labelled(data, labels, CaseType.SPLIT_OR_CREDIT_NOTE):
        rows = [_rows(batch)[r] for r in label.true_row_ids]
        if label.detail == "credit_note":
            invoice_row, note = rows if rows[0].doc_type is DocType.INVOICE else rows[::-1]
            assert note.doc_type is DocType.CREDIT_NOTE
            assert note.original_invoice_number == inv.invoice_number
            assert note.taxable_paise < inv.taxable_paise
            assert (label.correct_status, label.correct_action) == (
                TrueStatus.CREDIT_NOTE,
                Action.ESCALATE,
            )
            assert label.itc_at_risk_paise == note.tax_paise
        else:
            assert len(rows) == (3 if label.detail == "split_in_three" else 2)
            assert sum(r.taxable_paise for r in rows) == inv.taxable_paise
            assert abs(sum(r.tax_paise for r in rows) - inv.tax_paise) < len(rows)
            assert inv.invoice_number in {r.invoice_number for r in rows}
            assert label.correct_action is Action.RELEASE_FULL


def test_2b_only_rows_have_no_invoice_in_the_books(root: Path, data: dict[int, BatchData]) -> None:
    for b in BATCHES:
        only = load_gstr2b_only(root, b)
        assert len(only) == CFG.gstr2b_only_rows
        booked = {(i.supplier_gstin, i.invoice_number) for i in data[b].register}
        rows = _rows(data[b])
        for entry in only:
            row = rows[entry.row_id]
            assert (row.supplier_gstin, row.invoice_number) not in booked


def _contract_amounts(
    data: dict[int, BatchData], labels: dict[int, list[GroundTruth]]
) -> dict[str, int]:
    """Vendor id -> taxable value, for vendors whose clean invoices all share one amount."""
    amounts: dict[str, set[int]] = {}
    for _, inv, _ in _all_labelled(data, labels, CaseType.CLEAN):
        amounts.setdefault(inv.vendor_id, set()).add(inv.taxable_paise)
    counts = Counter(inv.vendor_id for _, inv, _ in _all_labelled(data, labels, CaseType.CLEAN))
    return {v: next(iter(a)) for v, a in amounts.items() if len(a) == 1 and counts[v] >= 3}


def test_contract_vendors_bill_one_fixed_amount(
    data: dict[int, BatchData], labels: dict[int, list[GroundTruth]]
) -> None:
    contracts = _contract_amounts(data, labels)
    assert len(contracts) == CFG.fixed_price_vendors
    for b in BATCHES:
        from_contracts = [i for i in data[b].register if i.vendor_id in contracts]
        # Roughly fixed_price_share of the batch; loose bounds, it is a random draw.
        assert 0.5 * CFG.fixed_price_share < len(from_contracts) / len(data[b].register) < 0.4


def test_some_2b_only_rows_are_unbooked_contract_deliveries(
    root: Path, data: dict[int, BatchData], labels: dict[int, list[GroundTruth]]
) -> None:
    contracts = _contract_amounts(data, labels)
    vendor_of = {v.gstin: v.vendor_id for v in data[1].vendors}
    for b in BATCHES:
        rows = _rows(data[b])
        at_contract_price = [
            r
            for entry in load_gstr2b_only(root, b)
            if (r := rows[entry.row_id]).taxable_paise == contracts.get(vendor_of[r.supplier_gstin])
        ]
        assert len(at_contract_price) >= CFG.gstr2b_only_fixed_price


def test_vendor_file_does_not_reveal_contracts(root: Path) -> None:
    assert columns(Vendor) == ["vendor_id", "name", "gstin", "state_code"]
    header = (root / "vendors.csv").read_text(encoding="utf-8").splitlines()[0]
    assert "price" not in header and "taxable" not in header


# --- the agent can't see the answers ---------------------------------------------------


def test_files_the_agent_reads_hold_no_answer_columns(root: Path) -> None:
    answer_columns = set(columns(GroundTruth)) - {"invoice_id", "batch"}
    for name in ("purchase_register", "gstr2b", "filings", "prior_payouts"):
        header = (root / "batch_1" / f"{name}.csv").read_text(encoding="utf-8").splitlines()[0]
        assert not answer_columns & set(header.split(","))


# --- number helpers --------------------------------------------------------------------


def test_financial_year() -> None:
    assert financial_year("2026-04") == "26-27"
    assert financial_year("2027-03") == "26-27"


@pytest.mark.parametrize(
    ("typo", "number", "expected"),
    [
        ("separator_or_case", "INV-0042", "inv0042"),
        ("leading_zero_dropped", "INV-0042", "INV-042"),
        ("dropped_digit", "INV-1042", None),  # any non-zero digit; checked below
        ("transposed_digits", "INV-12", "INV-21"),
        ("prefix_changed", "ABC00042", "AB00042"),
        ("prefix_changed", "0042/26-27", "INV-0042/26-27"),
    ],
)
def test_typo_examples(typo: str, number: str, expected: str | None) -> None:
    func = {**SEEN_TYPOS, **UNSEEN_TYPOS}[typo]
    result = func(number, random.Random(0))
    if expected is None:
        assert result is not None and len(result) == len(number) - 1
    else:
        assert result == expected


def test_a_typo_never_looks_like_another_issued_number() -> None:
    issued = {"INV-0042", "INV-042", "INV-0142"}
    for seed in range(50):
        typed, name = apply_typo("INV-0142", random.Random(seed), SEEN_TYPOS, issued)
        assert typed not in issued
        assert loose_key(typed) not in {loose_key("INV-0042")} or name in NORMALISABLE_TYPOS
