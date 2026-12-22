"""The payout executor (PLAN.md, 4.9): pays approved instructions, once each.

For every approved instruction of a batch, in order:

1. **Re-check right before paying.** The batch's kill switch (B6), the review
   document still matching what the person approved, and every money bound
   (B1-B4, B9-B11) re-derived from the invoices, prior payouts and what this
   executor already sent. A failed bound refuses that payout (REFUSED).
2. **Write ahead.** The SUBMITTING state and a `payout_intent` event are
   committed *before* the gateway is called, so after a crash the executor
   knows which calls may have gone out.
3. **Call the gateway** with a key derived from the payout itself. If the
   answer is lost or the gateway is down, the payout is FAILED_RETRYABLE, the
   untouched ones become PENDING, and the run stops.
4. **Resume.** Next run, anything that may have gone out (SUBMITTING,
   FAILED_RETRYABLE) is first looked up by its key; only if the gateway has
   no such payout is it sent, with the same key. One key, one payout (B7).
5. **Confirm.** SENT payouts are looked up and `states.apply_result` decides
   what the answer means. The webhook (`webhook.py`) uses the same function, so
   polling and webhooks can't disagree.

Every state change is written with its audit event in one transaction.
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from invoiceguard.approval.queue import document_hash, kill_switch, same_person
from invoiceguard.data_gen.files import BatchData
from invoiceguard.db.audit import ChainCheck, verify_chain, write_atomically
from invoiceguard.db.events import EventType, record
from invoiceguard.db.models import ApprovedInstruction, Payout, QueueItem
from invoiceguard.domain import Action, InvoiceStatus, normalise_invoice_number
from invoiceguard.payouts.gateway import (
    GatewayMisconfigured,
    GatewayRejected,
    GatewayUnavailable,
    PayoutGateway,
    PayoutRequest,
    Result,
    idempotency_key,
)
from invoiceguard.payouts.states import (
    APPROVED,
    MAYBE_SENT,
    MONEY_OUT,
    PENDING,
    REFUSED,
    SENT,
    SUBMITTING,
    TO_DO,
    apply_result,
    mark_failed,
    set_state,
)
from invoiceguard.policy import Decision, Rules, paid_so_far, violations
from invoiceguard.policy.bounds import B11

# A look-up that fails, for any reason, says nothing about the payout itself.
LOOK_UP_ERRORS = (GatewayUnavailable, GatewayMisconfigured, GatewayRejected)


@dataclass
class PayRun:
    batch: int
    gateway: str
    states: Counter[str] = field(default_factory=Counter)
    stopped: str = ""  # why the run stopped early; "" when it went through
    chain: ChainCheck | None = None


class _Stop(Exception):
    pass


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _decision(item: QueueItem) -> Decision:
    doc = item.document
    review = doc["hold_review_by"]
    return Decision(
        invoice_id=doc["invoice_id"],
        status=InvoiceStatus(doc["status"]),
        action=Action(doc["action"]),
        hold_paise=doc["hold_paise"],
        release_paise=doc["release_paise"],
        note=doc["note"],
        legal_basis=doc["legal_basis"],
        hold_review_by=date.fromisoformat(review) if review else None,
        bounds=tuple(doc["bounds"]),
    )


def _create_rows(session: Session, batch: int, gateway: str) -> None:
    """One executor row per approved instruction of the batch (idempotent)."""
    have = set(session.scalars(select(Payout.instruction_id).filter_by(batch=batch)))
    for ins in session.scalars(
        select(ApprovedInstruction).filter_by(batch=batch).order_by(ApprovedInstruction.id)
    ):
        if ins.id in have:
            continue
        item = session.get(QueueItem, ins.queue_item_id)
        assert item is not None  # a foreign key guarantees it
        key = idempotency_key(batch, ins.invoice_id, item.action, ins.amount_paise)
        session.add(
            Payout(
                instruction_id=ins.id,
                batch=batch,
                invoice_id=ins.invoice_id,
                vendor_id=ins.vendor_id,
                amount_paise=ins.amount_paise,
                idempotency_key=key,
                state=APPROVED,
                gateway=gateway,
                attempts=0,
                updated_at=_now(),
            )
        )
    session.flush()


def recheck(session: Session, p: Payout, data: BatchData, rules: Rules, as_of: date) -> list[str]:
    """Every reason not to pay `p` now. Empty means pay."""
    ins = session.get(ApprovedInstruction, p.instruction_id)
    item = session.get(QueueItem, ins.queue_item_id) if ins else None
    if ins is None or item is None:
        return [f"{p.invoice_id}: no approved instruction"]
    if document_hash(item.document) != ins.decision_hash or item.state != "approved":
        return [f"{p.invoice_id}: the decision is not the one a person approved"]
    if ins.amount_paise != p.amount_paise or item.release_paise != p.amount_paise:
        return [f"{p.invoice_id}: the amount is not the approved amount"]
    if p.amount_paise > rules.second_approval_above and (
        item.first_approver is None or same_person(item.first_approver, ins.approver)
    ):
        return [f"{B11} {p.invoice_id}: a payment this large needs two people's approval"]

    # The whole batch's approved decisions, so the caps (B3, B4) see every payout.
    approved = [
        _decision(q)
        for q in session.scalars(select(QueueItem).filter_by(batch=p.batch, state="approved"))
    ]
    invoices = {i.invoice_id: i for i in data.register}
    by_number = paid_so_far(data.prior_payouts)
    paid = {
        i.invoice_id: by_number.get((i.vendor_id, normalise_invoice_number(i.invoice_number)), 0)
        for i in data.register
    }
    # Money this executor already sent for the same invoice under another key (B1). A
    # follow-up batch lists our own earlier payouts as prior payouts: count those once.
    counted = {prior.payout_id for prior in data.prior_payouts}
    for other in session.scalars(select(Payout).where(Payout.invoice_id == p.invoice_id)):
        if other.id == p.id:
            continue
        if other.idempotency_key in counted:
            if other.state not in MONEY_OUT:
                return [f"{p.invoice_id}: an earlier payment for it came back; check it first"]
        elif other.state in MONEY_OUT:
            paid[other.invoice_id] = paid.get(other.invoice_id, 0) + other.amount_paise
    found = violations(approved, invoices, paid, rules=rules, as_of=as_of)
    mine = (f" {p.invoice_id}:", f" {p.vendor_id}:")
    return [v for v in found if any(m in v for m in mine) or v.startswith("B4:")]


def _write_ahead(
    session: Session, p: Payout, data: BatchData, rules: Rules, as_of: date, gateway: str
) -> bool:
    """Commit SUBMITTING before the call. False if the payout must not be sent."""
    if p.state not in TO_DO:  # another run, or a webhook, finished it since we looked
        return False
    if kill_switch(session, p.batch) is not None:
        raise _Stop("kill switch")
    reasons = recheck(session, p, data, rules, as_of)
    if reasons:
        set_state(session, p, REFUSED, last_error="; ".join(reasons))
        record(
            session,
            EventType.PAYOUT_REFUSED,
            batch=p.batch,
            invoice_id=p.invoice_id,
            idempotency_key=p.idempotency_key,
            reasons=reasons,
        )
        return False
    set_state(session, p, SUBMITTING, attempts=p.attempts + 1, last_error=None)
    record(
        session,
        EventType.PAYOUT_INTENT,
        batch=p.batch,
        invoice_id=p.invoice_id,
        idempotency_key=p.idempotency_key,
        vendor_id=p.vendor_id,
        amount_paise=p.amount_paise,
        attempt=p.attempts,
        gateway=gateway,
    )
    return True


def _reload(session: Session, payout_id: int) -> Payout:
    p = session.get(Payout, payout_id)
    assert p is not None
    return p


def _pay_one(
    factory: sessionmaker[Session],
    gateway: PayoutGateway,
    payout_id: int,
    data: BatchData,
    rules: Rules,
    as_of: date,
) -> None:
    with factory() as s:
        p = _reload(s, payout_id)
        state, key = p.state, p.idempotency_key
        request = PayoutRequest(key, p.batch, p.invoice_id, p.vendor_id, p.amount_paise)

    if state in MAYBE_SENT:  # it may have gone out last time: look before sending again
        found = gateway.get(key)
        if found is not None:
            write_atomically(
                factory,
                lambda s: apply_result(
                    s, _reload(s, payout_id), found, found_on_retry=True, settle=False
                ),
            )
            return

    if not write_atomically(
        factory,
        lambda s: _write_ahead(s, _reload(s, payout_id), data, rules, as_of, gateway.name),
    ):
        return
    try:
        result = gateway.create(request)
    except GatewayUnavailable as err:
        _record_failure(factory, payout_id, str(err), retryable=True)
        raise _Stop(f"gateway unavailable at {request.invoice_id}: {err}") from err
    except GatewayMisconfigured as err:  # every later payout would be refused the same way
        _record_failure(factory, payout_id, str(err), retryable=True)
        raise _Stop(f"gateway refused our credentials: {err}") from err
    except GatewayRejected as err:
        _record_failure(factory, payout_id, str(err), retryable=False)
        return
    write_atomically(
        factory, lambda s: apply_result(s, _reload(s, payout_id), result, settle=False)
    )


def _record_failure(
    factory: sessionmaker[Session], payout_id: int, error: str, *, retryable: bool
) -> None:
    write_atomically(
        factory, lambda s: mark_failed(s, _reload(s, payout_id), error, retryable=retryable)
    )


def _ids(factory: sessionmaker[Session], batch: int, states: frozenset[str]) -> list[int]:
    with factory() as s:
        return list(
            s.scalars(
                select(Payout.id)
                .where(Payout.batch == batch, Payout.state.in_(states))
                .order_by(Payout.id)
            )
        )


def execute_batch(
    factory: sessionmaker[Session],
    gateway: PayoutGateway,
    data: BatchData,
    rules: Rules,
    *,
    as_of: date | None = None,
) -> PayRun:
    """Pay a batch's approved instructions, resuming whatever an earlier run left."""
    batch = data.info.batch
    when = as_of or data.info.as_of
    run = PayRun(batch=batch, gateway=gateway.name)
    write_atomically(factory, lambda s: _create_rows(s, batch, gateway.name))
    try:
        for payout_id in _ids(factory, batch, TO_DO):
            _pay_one(factory, gateway, payout_id, data, rules, when)
    except _Stop as stop:
        run.stopped = str(stop)
        write_atomically(factory, lambda s: _park(s, batch))
    except LOOK_UP_ERRORS as err:  # the look-up before a resend failed: send nothing
        run.stopped = f"gateway unavailable, look-up failed: {err}"
        write_atomically(factory, lambda s: _park(s, batch))
    if not run.stopped:
        for payout_id in _ids(factory, batch, frozenset({SENT})):
            try:
                found = gateway.get(_key(factory, payout_id))
            except LOOK_UP_ERRORS as err:
                run.stopped = f"gateway unavailable while confirming: {err}"
                break
            if found is not None:
                _record_answer(factory, payout_id, found)
    with factory() as s:
        run.states = Counter(s.scalars(select(Payout.state).filter_by(batch=batch)))
        run.chain = verify_chain(s)
    return run


def _record_answer(factory: sessionmaker[Session], payout_id: int, found: Result) -> None:
    write_atomically(factory, lambda s: apply_result(s, _reload(s, payout_id), found))


def _key(factory: sessionmaker[Session], payout_id: int) -> str:
    with factory() as s:
        return _reload(s, payout_id).idempotency_key


def _park(session: Session, batch: int) -> None:
    """After a stop, untouched payouts wait as PENDING for the next run."""
    for p in session.scalars(select(Payout).filter_by(batch=batch, state=APPROVED)):
        set_state(session, p, PENDING)
