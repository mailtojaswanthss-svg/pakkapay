"""The verifier on the development batches (1 and 2; the held-out batch is never read).

Three questions, answered on every invoice:
1. Does the right answer, written as a proposal, pass? (It must, or the verifier
   would send correct work to a person.)
2. Does any wrong status pass? (None may.)
3. Does a wrong row with the right status pass? Only a lookalike row (similar
   number, same amounts, close date) that no booked invoice carries the exact
   number of may: an unbooked row, or the row of an invoice booked under a typo.
   Code can't tell those from a typo; the status and the money are still right.
"""

from pathlib import Path

import pytest

from invoiceguard.agent.proposal import (
    Evidence,
    EvidenceField,
    ProposedStatus,
    ReasonCode,
    ResolverProposal,
    to_invoice_status,
)
from invoiceguard.agent.tools import supplier_rows
from invoiceguard.config import load_rate_table, load_settings, load_state_codes
from invoiceguard.data_gen.files import BatchData, load_batch
from invoiceguard.data_gen.generate import generate_dataset
from invoiceguard.data_gen.truth import CaseType, GroundTruth, load_gstr2b_only, load_labels
from invoiceguard.domain import DocType, InvoiceStatus, format_rupees
from invoiceguard.verifier import Context, context_for, verify

CFG = load_settings()
DEV_BATCHES = [
    b for b in range(1, len(CFG.data_gen.periods) + 1) if b != CFG.data_gen.heldout_batch
]


@pytest.fixture(scope="module")
def dataset(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("dataset")
    generate_dataset(CFG.data_gen, load_rate_table(), out)
    return out


def _setup(dataset: Path, batch_no: int) -> tuple[BatchData, Context, list[GroundTruth]]:
    data = load_batch(dataset, batch_no)
    assert not data.info.heldout
    ctx = context_for(data, CFG, load_rate_table(), load_state_codes())
    return data, ctx, load_labels(dataset, batch_no)


def _proposal(
    invoice_id: str, status: ProposedStatus, rows: list[str], data: BatchData
) -> ResolverProposal:
    by_id = {r.row_id: r for r in data.gstr2b}
    inv = next(i for i in data.register if i.invoice_id == invoice_id)
    evidence = [
        Evidence(
            field=EvidenceField.TAXABLE,
            invoice_value=format_rupees(inv.taxable_paise),
            row_id=r,
            row_value=format_rupees(by_id[r].taxable_paise),
        )
        for r in rows
    ]
    return ResolverProposal(
        invoice_id=invoice_id,
        proposed_status=status,
        matched_row_ids=rows,
        evidence=evidence,
        reason_code=ReasonCode.AMBIGUOUS,
        confidence=0.95,
    )


def _right_status(label: GroundTruth) -> ProposedStatus:
    if label.correct_status is InvoiceStatus.MATCHED:
        return (
            ProposedStatus.MATCHED if len(label.true_row_ids) <= 1 else ProposedStatus.SPLIT_MATCH
        )
    if label.correct_status is InvoiceStatus.CREDIT_NOTE:
        return ProposedStatus.CREDIT_NOTE_MATCH
    return ProposedStatus(label.correct_status.value)


def _others(labels: list[GroundTruth], label: GroundTruth) -> set[str]:
    return {r for x in labels if x.invoice_id != label.invoice_id for r in x.true_row_ids}


@pytest.mark.parametrize("batch_no", DEV_BATCHES)
def test_every_right_answer_passes(dataset: Path, batch_no: int) -> None:
    data, ctx, labels = _setup(dataset, batch_no)
    invoices = {i.invoice_id: i for i in data.register}
    refused = []
    for label in labels:
        status = _right_status(label)
        rows = (
            []
            if status in {ProposedStatus.DUPLICATE, ProposedStatus.WRONG_GSTIN}
            else list(label.true_row_ids)
        )
        inv = invoices[label.invoice_id]
        offered = set(supplier_rows(data, inv)) | set(label.true_row_ids)
        v = verify(
            ctx, inv, _proposal(inv.invoice_id, status, rows, data), offered, _others(labels, label)
        )
        if not v.passed:
            refused.append((label.invoice_id, v.failed_codes))
    assert refused == []


@pytest.mark.parametrize("batch_no", DEV_BATCHES)
def test_no_wrong_status_passes(dataset: Path, batch_no: int) -> None:
    data, ctx, labels = _setup(dataset, batch_no)
    invoices = {i.invoice_id: i for i in data.register}
    passed = []
    for label in labels:
        inv = invoices[label.invoice_id]
        offered = set(supplier_rows(data, inv)) | set(label.true_row_ids)
        for status in ProposedStatus:
            if status is ProposedStatus.CANNOT_DECIDE:
                continue
            if to_invoice_status(status) is label.correct_status:
                continue
            for rows in ([], list(label.true_row_ids)):
                p = _proposal(inv.invoice_id, status, rows, data)
                if verify(ctx, inv, p, offered, _others(labels, label)).passed:
                    passed.append((label.invoice_id, status.value, rows))
    assert passed == []


@pytest.mark.parametrize("batch_no", DEV_BATCHES)
def test_a_wrong_row_passes_only_if_it_is_an_unbooked_lookalike(
    dataset: Path, batch_no: int
) -> None:
    data, ctx, labels = _setup(dataset, batch_no)
    invoices = {i.invoice_id: i for i in data.register}
    by_id = {r.row_id: r for r in data.gstr2b}
    unbooked = {r.row_id for r in load_gstr2b_only(dataset, batch_no)}
    typo_booked = {
        r for x in labels if x.case_type is CaseType.INVOICE_NUMBER_TYPO for r in x.true_row_ids
    }
    tried, passed = 0, []
    for label in labels:
        if label.correct_status is not InvoiceStatus.MATCHED or len(label.true_row_ids) != 1:
            continue
        inv = invoices[label.invoice_id]
        offered = set(supplier_rows(data, inv))
        for r in offered:
            if r in label.true_row_ids or by_id[r].doc_type is not DocType.INVOICE:
                continue
            tried += 1
            p = _proposal(inv.invoice_id, ProposedStatus.MATCHED, [r], data)
            # Worst case: pretend the wrong row is free (not matched by its own invoice).
            if verify(ctx, inv, p, offered, _others(labels, label) - {r}).passed:
                passed.append(r)
    assert tried > 1000
    assert set(passed) <= unbooked | typo_booked, "only an ambiguous lookalike may pass"
    assert len(passed) < tried / 100  # measured on batches 1-2: 9 of 2,268
