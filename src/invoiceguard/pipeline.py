"""Run one batch end to end and record every step in the audit chain (PLAN.md, 4.7).

matcher -> (model and verifier, for the model arms) -> policy and bounds -> audit
-> approval queue.

Everything is worked out first; then the whole batch (its audit events and its
queue items) is written in one transaction, so neither ever holds half a
batch. The chain is verified at the end. Nothing here approves or pays: a
person approves through the API, and the executor pays (Phase 9).
"""

from collections import Counter
from dataclasses import dataclass

from sqlalchemy.orm import Session, sessionmaker

from invoiceguard.approval.queue import enqueue
from invoiceguard.config import load_state_codes
from invoiceguard.data_gen.files import BatchData
from invoiceguard.db.audit import ChainCheck, verify_chain, write_atomically
from invoiceguard.db.events import EventType, record
from invoiceguard.evaluation.arms import ArmFn, ArmRun, ModelStep
from invoiceguard.evaluation.run import HeldOutRefused, with_policy
from invoiceguard.matcher import BatchMatch, match_batch
from invoiceguard.policy import Decision, Rules
from invoiceguard.settings import AppSettings


@dataclass(frozen=True)
class BatchRecord:
    run: ArmRun
    events: int
    queued: int  # decisions now waiting for a person to approve a payout
    chain: ChainCheck


def run_batch(
    factory: sessionmaker[Session],
    data: BatchData,
    cfg: AppSettings,
    arm: str,
    fn: ArmFn,
    *,
    final: bool = False,
) -> BatchRecord:
    """Decide one batch with one arm, write its audit trail, and verify the chain."""
    if data.info.heldout and not final:
        raise HeldOutRefused(f"batch {data.info.batch} is held out; only the final run reads it")
    match = match_batch(data, cfg.matcher, load_state_codes())
    run = with_policy(fn(data, match, cfg), data, Rules.from_settings(cfg))
    events, queued = write_atomically(factory, lambda s: _write(s, data, match, run))
    with factory() as session:
        chain = verify_chain(session)
    return BatchRecord(run=run, events=events, queued=queued, chain=chain)


def _write(session: Session, data: BatchData, match: BatchMatch, run: ArmRun) -> tuple[int, int]:
    batch = data.info.batch
    results = {r.invoice_id: r for r in match.results}
    steps = {s.invoice_id: s for s in run.steps}
    written = 1
    record(
        session,
        EventType.BATCH_STARTED,
        batch=batch,
        arm=run.arm,
        as_of=data.info.as_of,
        invoices=len(run.decisions),
    )
    for d in sorted(run.decisions, key=lambda x: x.invoice_id):
        result = results[d.invoice_id]
        record(
            session,
            EventType.MATCHED,
            batch=batch,
            invoice_id=d.invoice_id,
            status=result.status.value,
            reasons=[str(r) for r in result.reasons],
            row_ids=list(result.row_ids),
            candidate_row_ids=[c.row_id for c in result.candidates],
        )
        written += 1
        if d.invoice_id in steps:
            written += _write_step(session, batch, steps[d.invoice_id])
        _write_decision(session, batch, d)
        written += 1
    by_action = Counter(d.action.value for d in run.decisions)
    record(
        session,
        EventType.BATCH_FINISHED,
        batch=batch,
        arm=run.arm,
        decisions=len(run.decisions),
        by_action=dict(sorted(by_action.items())),
        release_paise=sum(d.release_paise for d in run.decisions),
        bound_violations=list(run.bound_violations),
    )
    queued = enqueue(session, batch, run.arm, run.decisions, data.register)
    return written + 1, queued


def _write_step(session: Session, batch: int, step: ModelStep) -> int:
    record(
        session,
        EventType.RESOLVER_PROPOSED,
        batch=batch,
        invoice_id=step.invoice_id,
        model=step.model,
        prompt_hash=step.prompt_hash,
        cost_usd=step.cost_usd,
        input_tokens=step.input_tokens,
        output_tokens=step.output_tokens,
        tool_calls=step.tool_calls,
        raw_output=step.raw_output,
        rejected=step.rejected,
    )
    if step.verification is None:
        return 1
    v = step.verification
    record(
        session,
        EventType.VERIFIED,
        batch=batch,
        invoice_id=step.invoice_id,
        passed=v.passed,
        final_status=v.final_status.value,
        checks=[c.model_dump() for c in v.checks],
    )
    return 2


def _write_decision(session: Session, batch: int, d: Decision) -> None:
    record(
        session,
        EventType.DECIDED,
        batch=batch,
        invoice_id=d.invoice_id,
        status=d.status.value,
        action=d.action.value,
        hold_paise=d.hold_paise,
        release_paise=d.release_paise,
        legal_basis=d.legal_basis,
        note=d.note,
        bounds=list(d.bounds),
        hold_review_by=d.hold_review_by,
    )
