"""The payout executor (PLAN.md, 4.9): pays approved instructions, once each.

For every approved instruction of a batch, in order:

1. **Re-check right before paying.** The batch's kill switch (B6), the review
   document still matching what the person approved, and every money bound
   (B1-B4, B9, B10) re-derived from the invoices, prior payouts and what this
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
5. **Confirm.** SENT payouts are looked up; `processed` becomes CONFIRMED, a
   failed final status becomes FAILED (a person decides what next; per
   Razorpay's guidance a new key is only ever used after a failure).

Every state change is written with its audit event in one transaction.
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from invoiceguard.approval.queue import document_hash, kill_switch
from invoiceguard.data_gen.files import BatchData
from invoiceguard.db.audit import ChainCheck, verify_chain, write_atomically
from invoiceguard.db.events import EventType, record
from invoiceguard.db.models import ApprovedInstruction, Payout, QueueItem
from invoiceguard.domain import Action, InvoiceStatus, normalise_invoice_number
from invoiceguard.payouts.gateway import (
    FINAL_FAILED,
    FINAL_OK,
    GatewayRejected,
    GatewayUnavailable,
    PayoutGateway,
    PayoutRequest,
    Result,
    idempotency_key,
)
from invoiceguard.policy import Decision, Rules, paid_so_far, violations

APPROVED, SUBMITTING, SENT, CONFIRMED = "APPROVED", "SUBMITTING", "SENT", "CONFIRMED"
FAILED_RETRYABLE, PENDING, REFUSED, FAILED = "FAILED_RETRYABLE", "PENDING", "REFUSED", "FAILED"
MAYBE_SENT = frozenset({SUBMITTING, FAILED_RETRYABLE})
TO_DO = frozenset({APPROVED, PENDING}) | MAYBE_SENT
MONEY_OUT = frozenset({SUBMITTING, FAILED_RETRYABLE, SENT, CONFIRMED})  # counted against B1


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


def _set(session: Session, p: Payout, state: str, **fields: object) -> None:
    p.state = state
    p.updated_at = _now()
    for name, value in fields.items():
        setattr(p, name, value)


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
    # Money this executor already sent for the same invoice under another key (B1).
    for other in session.scalars(select(Payout).where(Payout.invoice_id == p.invoice_id)):
        if other.id != p.id and other.state in MONEY_OUT:
            paid[other.invoice_id] = paid.get(other.invoice_id, 0) + other.amount_paise
    found = violations(approved, invoices, paid, rules=rules, as_of=as_of)
    mine = (f" {p.invoice_id}:", f" {p.vendor_id}:")
    return [v for v in found if any(m in v for m in mine) or v.startswith("B4:")]


def _write_ahead(
    session: Session, p: Payout, data: BatchData, rules: Rules, as_of: date, gateway: str
) -> bool:
    """Commit SUBMITTING before the call. False if a bound refused the payout."""
    if kill_switch(session, p.batch) is not None:
        raise _Stop("kill switch")
    reasons = recheck(session, p, data, rules, as_of)
    if reasons:
        _set(session, p, REFUSED, last_error="; ".join(reasons))
        record(
            session,
            EventType.PAYOUT_REFUSED,
            batch=p.batch,
            invoice_id=p.invoice_id,
            idempotency_key=p.idempotency_key,
            reasons=reasons,
        )
        return False
    _set(session, p, SUBMITTING, attempts=p.attempts + 1, last_error=None)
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


def _sent(session: Session, p: Payout, result: Result, *, found_on_retry: bool) -> None:
    if result.amount_paise != p.amount_paise:  # never trust a mismatched answer
        raise GatewayRejected(f"gateway paid {result.amount_paise}, expected {p.amount_paise}")
    _set(session, p, SENT, gateway_ref=result.gateway_ref, gateway_status=result.status)
    record(
        session,
        EventType.PAYOUT_SENT,
        batch=p.batch,
        invoice_id=p.invoice_id,
        idempotency_key=p.idempotency_key,
        gateway_ref=result.gateway_ref,
        status=result.status,
        found_on_retry=found_on_retry,
    )


def _failed(session: Session, p: Payout, error: str, *, retryable: bool) -> None:
    _set(session, p, FAILED_RETRYABLE if retryable else FAILED, last_error=error)
    record(
        session,
        EventType.PAYOUT_FAILED,
        batch=p.batch,
        invoice_id=p.invoice_id,
        idempotency_key=p.idempotency_key,
        error=error,
        retryable=retryable,
    )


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
                factory, lambda s: _sent(s, _reload(s, payout_id), found, found_on_retry=True)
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
    except GatewayRejected as err:
        _record_failure(factory, payout_id, str(err), retryable=False)
        return
    try:
        write_atomically(
            factory, lambda s: _sent(s, _reload(s, payout_id), result, found_on_retry=False)
        )
    except GatewayRejected as err:
        _record_failure(factory, payout_id, str(err), retryable=False)


def _record_failure(
    factory: sessionmaker[Session], payout_id: int, error: str, *, retryable: bool
) -> None:
    write_atomically(
        factory, lambda s: _failed(s, _reload(s, payout_id), error, retryable=retryable)
    )


def _confirm(session: Session, p: Payout, result: Result) -> None:
    if result.status == FINAL_OK:
        _set(session, p, CONFIRMED, gateway_status=result.status)
        record(
            session,
            EventType.PAYOUT_CONFIRMED,
            batch=p.batch,
            invoice_id=p.invoice_id,
            idempotency_key=p.idempotency_key,
            gateway_ref=result.gateway_ref,
        )
    elif result.status in FINAL_FAILED:
        _set(session, p, FAILED, gateway_status=result.status)
        record(
            session,
            EventType.PAYOUT_FAILED,
            batch=p.batch,
            invoice_id=p.invoice_id,
            idempotency_key=p.idempotency_key,
            error=f"payout ended {result.status}",
            retryable=False,
        )
    else:
        p.gateway_status = result.status  # still on its way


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
    except GatewayUnavailable as err:  # the look-up before a resend failed
        run.stopped = f"gateway unavailable: {err}"
        write_atomically(factory, lambda s: _park(s, batch))
    if not run.stopped:
        for payout_id in _ids(factory, batch, frozenset({SENT})):
            try:
                found = gateway.get(_key(factory, payout_id))
            except GatewayUnavailable as err:
                run.stopped = f"gateway unavailable while confirming: {err}"
                break
            if found is not None:
                _record_confirm(factory, payout_id, found)
    with factory() as s:
        run.states = Counter(s.scalars(select(Payout.state).filter_by(batch=batch)))
        run.chain = verify_chain(s)
    return run


def _record_confirm(factory: sessionmaker[Session], payout_id: int, found: Result) -> None:
    write_atomically(factory, lambda s: _confirm(s, _reload(s, payout_id), found))


def _key(factory: sessionmaker[Session], payout_id: int) -> str:
    with factory() as s:
        return _reload(s, payout_id).idempotency_key


def _park(session: Session, batch: int) -> None:
    """After a stop, untouched payouts wait as PENDING for the next run."""
    for p in session.scalars(select(Payout).filter_by(batch=batch, state=APPROVED)):
        _set(session, p, PENDING)
