"""The v2 audit event types (PLAN.md, Part 4.7).

Each event type has a fixed actor and a schema for what it records, so a
typo'd field or a missing amount fails at write time, not when someone reads
the log months later. Every event names its batch and, where it has one, its
invoice; together they let `invoice_history` rebuild why money moved.

Events are written through `record`, which calls v1's `append_event`, so they
join the same hash chain. Approval, payout and kill-switch events are defined
now and written from Phase 8 (approval queue) and Phase 9 (payouts).
"""

from datetime import date
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from invoiceguard.db.audit import append_event
from invoiceguard.db.models import AuditEvent


class EventType(StrEnum):
    BATCH_STARTED = "batch_started"
    MATCHED = "matched"
    RESOLVER_PROPOSED = "resolver_proposed"
    VERIFIED = "verified"
    DECIDED = "decided"
    BATCH_FINISHED = "batch_finished"
    FIRST_APPROVED = "first_approved"
    APPROVED = "approved"
    REJECTED = "rejected"
    PAYOUT_INTENT = "payout_intent"
    PAYOUT_SENT = "payout_sent"
    PAYOUT_FAILED = "payout_failed"
    PAYOUT_CONFIRMED = "payout_confirmed"
    PAYOUT_REFUSED = "payout_refused"
    PAYOUT_REVERSED = "payout_reversed"
    PAYOUT_NEEDS_REVIEW = "payout_needs_review"
    KILL_SWITCH = "kill_switch"


class _Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class BatchStarted(_Payload):
    arm: str
    as_of: date
    invoices: int = Field(ge=0)


class Matched(_Payload):
    status: str
    reasons: list[str]
    row_ids: list[str]
    candidate_row_ids: list[str]


class ResolverProposed(_Payload):
    model: str
    prompt_hash: str
    cost_usd: float = Field(ge=0)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    tool_calls: int = Field(ge=0)
    raw_output: str  # the structured output exactly as the model sent it
    rejected: str  # "" when the reply passed validation


class CheckResult(_Payload):
    code: str
    passed: bool
    detail: str


class Verified(_Payload):
    passed: bool
    final_status: str
    checks: list[CheckResult]


class Decided(_Payload):
    status: str
    action: str
    hold_paise: int = Field(ge=0)
    release_paise: int = Field(ge=0)
    legal_basis: str
    note: str
    bounds: list[str]  # bounds that changed this decision
    hold_review_by: date | None


class BatchFinished(_Payload):
    arm: str
    decisions: int = Field(ge=0)
    by_action: dict[str, int]
    release_paise: int = Field(ge=0)
    bound_violations: list[str]  # from the independent re-check; must be empty


class Approved(_Payload):
    approver: str = Field(min_length=1)
    release_paise: int = Field(gt=0)
    decision_hash: str  # hash of the exact decision the approver saw
    document: dict[str, Any]  # the review document itself, as shown


class Rejected(_Payload):
    approver: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    decision_hash: str


class PayoutIntent(_Payload):
    idempotency_key: str
    vendor_id: str
    amount_paise: int = Field(gt=0)
    attempt: int = Field(ge=1)
    gateway: str


class PayoutSent(_Payload):
    idempotency_key: str
    gateway_ref: str
    status: str
    found_on_retry: bool  # True when a lost reply was recovered by looking the key up


class PayoutFailed(_Payload):
    idempotency_key: str
    error: str
    retryable: bool  # True: may have gone out; retried later with the same key


class PayoutRefused(_Payload):
    idempotency_key: str
    reasons: list[str] = Field(min_length=1)  # the bounds that failed right before paying


class PayoutConfirmed(_Payload):
    idempotency_key: str
    gateway_ref: str


class PayoutReversed(_Payload):
    idempotency_key: str
    gateway_ref: str
    amount_paise: int = Field(gt=0)  # what came back
    previous_state: str  # CONFIRMED when the bank returned it after success


class PayoutNeedsReview(_Payload):
    idempotency_key: str
    gateway_ref: str
    status: str
    expected_paise: int = Field(gt=0)
    gateway_paise: int
    reason: str = Field(min_length=1)


class KillSwitch(_Payload):
    set_by: str = Field(min_length=1)
    reason: str


SCHEMAS: dict[EventType, tuple[str, type[_Payload]]] = {
    EventType.BATCH_STARTED: ("system", BatchStarted),
    EventType.MATCHED: ("system", Matched),
    EventType.RESOLVER_PROPOSED: ("agent", ResolverProposed),
    EventType.VERIFIED: ("system", Verified),
    EventType.DECIDED: ("system", Decided),
    EventType.BATCH_FINISHED: ("system", BatchFinished),
    EventType.FIRST_APPROVED: ("human", Approved),  # the first of two people (B11)
    EventType.APPROVED: ("human", Approved),
    EventType.REJECTED: ("human", Rejected),
    EventType.PAYOUT_INTENT: ("system", PayoutIntent),
    EventType.PAYOUT_SENT: ("system", PayoutSent),
    EventType.PAYOUT_FAILED: ("system", PayoutFailed),
    EventType.PAYOUT_CONFIRMED: ("system", PayoutConfirmed),
    EventType.PAYOUT_REFUSED: ("system", PayoutRefused),
    EventType.PAYOUT_REVERSED: ("system", PayoutReversed),
    EventType.PAYOUT_NEEDS_REVIEW: ("system", PayoutNeedsReview),
    EventType.KILL_SWITCH: ("human", KillSwitch),
}


def record(
    session: Session,
    event: EventType,
    *,
    batch: int,
    invoice_id: str | None = None,
    **fields: Any,
) -> AuditEvent:
    """Validate one event against its schema and append it to the chain. The caller commits."""
    actor, schema = SCHEMAS[event]
    payload = schema(**fields)  # raises pydantic.ValidationError on a bad or missing field
    inputs: dict[str, Any] = {"batch": batch}
    if invoice_id is not None:
        inputs["invoice_id"] = invoice_id
    return append_event(session, actor, event.value, inputs, payload.model_dump(mode="json"))


def invoice_history(session: Session, invoice_id: str) -> list[AuditEvent]:
    """Every event about one invoice, oldest first: the why behind its money."""
    events = session.scalars(select(AuditEvent).order_by(AuditEvent.id))
    return [e for e in events if e.inputs.get("invoice_id") == invoice_id]
