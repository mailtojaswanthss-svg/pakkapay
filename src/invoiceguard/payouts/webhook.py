"""RazorpayX payout webhooks: Razorpay tells us a payout's status changed.

Facts used (razorpay.com/docs/webhooks and /docs/webhooks/payloads/x/payouts,
read 22 Dec 2026):
- `X-Razorpay-Signature` is the hex HMAC-SHA256 of the raw request body, keyed
  with the webhook secret. The body must not be parsed and re-written first.
- Delivery is at least once and in no fixed order. `x-razorpay-event-id` is
  unique per event. Any answer but 2xx, or none within 5 seconds, is retried
  for up to 24 hours.
- The payout is at `payload.payout.entity`.

What this trusts: a valid signature proves the *body* came from Razorpay. The
event id header is not signed, so a captured request could be replayed under a
new id. That is harmless: `apply_result` is safe to repeat, and the event id
only saves work and keeps the record tidy.

Nothing here can approve, create or send a payout.
"""

import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from invoiceguard.db.models import Payout, WebhookEvent
from invoiceguard.payouts.gateway import Result
from invoiceguard.payouts.states import apply_result

MAX_BODY_BYTES = 64 * 1024
APPLIED, NO_CHANGE = "applied", "no_change"
DUPLICATE, IGNORED, UNKNOWN_PAYOUT = "duplicate", "ignored", "unknown_payout"


class BadSignature(Exception):
    """Not signed with our secret: record nothing, say nothing about why."""


class BadPayload(Exception):
    """Signed, but not something we can read."""


@dataclass(frozen=True)
class Event:
    event_id: str
    name: str  # e.g. payout.processed
    reference_id: str  # our idempotency key; "" when the event has no payout of ours
    result: Result | None  # None for events that carry no payout (downtime notices)


def check_signature(body: bytes, signature: str, secret: str) -> None:
    expected = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    # Compared as bytes: compare_digest refuses non-ASCII text, which a caller controls.
    if not hmac.compare_digest(expected.encode("ascii"), signature.encode("utf-8")):
        raise BadSignature


def parse(body: bytes, event_id: str) -> Event:
    """Read a body whose signature was already checked."""
    try:
        doc: Any = json.loads(body)
        name = str(doc["event"])
        payload = doc["payload"]
        if "payout" not in payload:
            return Event(event_id, name, "", None)
        entity = payload["payout"]["entity"]
        amount = entity["amount"]
        if type(amount) is not int:
            raise BadPayload("the amount is not a whole number of paise")
        result = Result(str(entity["id"]), str(entity["status"]), amount)
        return Event(event_id, name, str(entity.get("reference_id") or ""), result)
    except (KeyError, TypeError, AttributeError, ValueError) as err:
        raise BadPayload("not a readable Razorpay event") from err


def receive(session: Session, event: Event) -> str:
    """Apply one event inside the caller's transaction and say what happened."""
    seen = session.scalars(select(WebhookEvent).filter_by(event_id=event.event_id)).first()
    if seen is not None:
        return DUPLICATE
    outcome = _apply(session, event)
    session.add(
        WebhookEvent(
            event_id=event.event_id,
            event=event.name,
            gateway_ref=event.result.gateway_ref if event.result else None,
            status=event.result.status if event.result else None,
            outcome=outcome,
            received_at=datetime.now(UTC).isoformat(),
        )
    )
    session.flush()
    return outcome


def _apply(session: Session, event: Event) -> str:
    if event.result is None:
        return IGNORED
    payout = session.scalars(select(Payout).filter_by(idempotency_key=event.reference_id)).first()
    if payout is None or payout.gateway_ref not in (None, event.result.gateway_ref):
        return UNKNOWN_PAYOUT  # e.g. a payout made by hand in the dashboard
    return APPLIED if apply_result(session, payout, event.result) else NO_CHANGE
