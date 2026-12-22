"""Payout states, and the one place that decides what a gateway's answer means.

The executor (which asks the gateway) and the webhook (which the gateway calls)
both go through `apply_result`, so a payout can't end up in two different states
depending on who heard the news first.

Two rules shape it:

- **FAILED means no money left.** If money may have gone out in a way we did not
  expect (a different amount, a payout we thought was refused), the state is
  NEEDS_REVIEW: it still counts as money out (B1) and a person looks.
- **Answers can be late, repeated or out of order.** Razorpay delivers webhooks
  at least once and in no fixed order, so an answer that no longer applies
  changes nothing. The one step back allowed is processed -> reversed: a bank
  can return money after the payout was reported as done.
"""

from datetime import UTC, datetime

from sqlalchemy.orm import Session

from invoiceguard.db.events import EventType, record
from invoiceguard.db.models import Payout
from invoiceguard.payouts.gateway import FINAL_FAILED, FINAL_OK, REVERSED_STATUS, Result

APPROVED, SUBMITTING, SENT, CONFIRMED = "APPROVED", "SUBMITTING", "SENT", "CONFIRMED"
FAILED_RETRYABLE, PENDING, REFUSED, FAILED = "FAILED_RETRYABLE", "PENDING", "REFUSED", "FAILED"
REVERSED, NEEDS_REVIEW = "REVERSED", "NEEDS_REVIEW"

MAYBE_SENT = frozenset({SUBMITTING, FAILED_RETRYABLE})
TO_DO = frozenset({APPROVED, PENDING}) | MAYBE_SENT
MONEY_OUT = MAYBE_SENT | {SENT, CONFIRMED, NEEDS_REVIEW}  # counted against B1
OPEN = MAYBE_SENT | {SENT}  # an answer from the gateway is expected


def set_state(session: Session, p: Payout, state: str, **fields: object) -> None:
    p.state = state
    p.updated_at = datetime.now(UTC).isoformat()
    for name, value in fields.items():
        setattr(p, name, value)


def _event(session: Session, p: Payout, event: EventType, **fields: object) -> None:
    record(
        session,
        event,
        batch=p.batch,
        invoice_id=p.invoice_id,
        idempotency_key=p.idempotency_key,
        **fields,
    )


def mark_failed(session: Session, p: Payout, error: str, *, retryable: bool) -> None:
    """No answer (retryable) or a refusal. Ignored if a real answer arrived meanwhile."""
    if p.state not in OPEN:
        return
    set_state(session, p, FAILED_RETRYABLE if retryable else FAILED, last_error=error)
    _event(session, p, EventType.PAYOUT_FAILED, error=error, retryable=retryable)


def _needs_review(session: Session, p: Payout, result: Result, reason: str) -> None:
    set_state(
        session,
        p,
        NEEDS_REVIEW,
        gateway_ref=result.gateway_ref,
        gateway_status=result.status,
        last_error=reason,
    )
    _event(
        session,
        p,
        EventType.PAYOUT_NEEDS_REVIEW,
        gateway_ref=result.gateway_ref,
        status=result.status,
        expected_paise=p.amount_paise,
        gateway_paise=result.amount_paise,
        reason=reason,
    )


def _mark_sent(session: Session, p: Payout, result: Result, *, found_on_retry: bool) -> None:
    set_state(session, p, SENT, gateway_ref=result.gateway_ref, gateway_status=result.status)
    _event(
        session,
        p,
        EventType.PAYOUT_SENT,
        gateway_ref=result.gateway_ref,
        status=result.status,
        found_on_retry=found_on_retry,
    )


def apply_result(
    session: Session,
    p: Payout,
    result: Result,
    *,
    found_on_retry: bool = False,
    settle: bool = True,
) -> bool:
    """Update `p` from the gateway's answer. True if anything changed.

    `settle=False` records only that the payout was made (SENT); the executor
    uses it right after the call and confirms at the end of the run.
    """
    paid = result.status == FINAL_OK
    if p.state == CONFIRMED:
        if result.status == REVERSED_STATUS:
            _reverse(session, p, result)
            return True
        if result.status in FINAL_FAILED:
            _needs_review(session, p, result, f"was confirmed, now reported {result.status}")
            return True
        return False
    if p.state not in OPEN:
        # Finished on our side. A payment for something we believe was never paid is
        # exactly what a person must see; anything else is old news.
        if paid and p.state in {APPROVED, PENDING, REFUSED, FAILED}:
            _needs_review(session, p, result, f"paid by the gateway while {p.state} here")
            return True
        return False

    if result.amount_paise != p.amount_paise:
        why = f"gateway amount {result.amount_paise}, expected {p.amount_paise}"
        _needs_review(session, p, result, why)
        return True
    changed = False
    if p.state in MAYBE_SENT:
        _mark_sent(session, p, result, found_on_retry=found_on_retry)
        changed = True
    if not settle:
        return changed
    if paid:
        set_state(session, p, CONFIRMED, gateway_status=result.status)
        _event(session, p, EventType.PAYOUT_CONFIRMED, gateway_ref=p.gateway_ref)
        return True
    if result.status == REVERSED_STATUS:
        _reverse(session, p, result)
        return True
    if result.status in FINAL_FAILED:
        error = f"payout ended {result.status}"
        set_state(session, p, FAILED, gateway_status=result.status, last_error=error)
        _event(session, p, EventType.PAYOUT_FAILED, error=error, retryable=False)
        return True
    if p.gateway_status != result.status:  # still on its way
        p.gateway_status = result.status
        changed = True
    return changed


def _reverse(session: Session, p: Payout, result: Result) -> None:
    was = p.state
    set_state(
        session,
        p,
        REVERSED,
        gateway_status=result.status,
        last_error="the bank returned the money; a person decides what next",
    )
    _event(
        session,
        p,
        EventType.PAYOUT_REVERSED,
        gateway_ref=result.gateway_ref,
        amount_paise=p.amount_paise,
        previous_state=was,
    )
