"""Append-only, hash-chained audit log.

Every event stores the hash of the event before it, so editing or removing a
row in the database file breaks the chain and `verify_chain` reports where.
The database triggers stop edits through SQL; the chain catches edits made
some other way (for example, by changing the file directly).
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from invoiceguard.db.models import AuditEvent

GENESIS_HASH = "0" * 64
ACTORS = frozenset({"agent", "human", "system"})


def _event_hash(
    timestamp: str,
    actor: str,
    action: str,
    inputs: dict[str, Any],
    outputs: dict[str, Any],
    prev_hash: str,
) -> str:
    payload = json.dumps(
        [timestamp, actor, action, inputs, outputs, prev_hash],
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def append_event(
    session: Session,
    actor: str,
    action: str,
    inputs: dict[str, Any] | None = None,
    outputs: dict[str, Any] | None = None,
) -> AuditEvent:
    """Add one event to the end of the log. The caller commits."""
    if actor not in ACTORS:
        raise ValueError(f"actor must be one of {sorted(ACTORS)}, got {actor!r}")
    # Round-trip through JSON so the stored values hash the same when read back.
    inputs = json.loads(json.dumps(inputs or {}, default=str))
    outputs = json.loads(json.dumps(outputs or {}, default=str))

    last = session.scalars(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(1)).first()
    prev_hash = last.hash if last else GENESIS_HASH
    timestamp = datetime.now(UTC).isoformat()
    entry = AuditEvent(
        timestamp=timestamp,
        actor=actor,
        action=action,
        inputs=inputs,
        outputs=outputs,
        prev_hash=prev_hash,
        hash=_event_hash(timestamp, actor, action, inputs, outputs, prev_hash),
    )
    session.add(entry)
    session.flush()
    return entry


@dataclass(frozen=True)
class ChainCheck:
    ok: bool
    checked: int
    first_bad_id: int | None = None
    reason: str | None = None


def verify_chain(session: Session) -> ChainCheck:
    """Recompute every hash in order and report the first broken link."""
    prev_hash = GENESIS_HASH
    count = 0
    for entry in session.scalars(select(AuditEvent).order_by(AuditEvent.id)):
        count += 1
        if entry.prev_hash != prev_hash:
            return ChainCheck(False, count, entry.id, "prev_hash does not match previous event")
        expected = _event_hash(
            entry.timestamp, entry.actor, entry.action, entry.inputs, entry.outputs, entry.prev_hash
        )
        if entry.hash != expected:
            return ChainCheck(False, count, entry.id, "event content does not match its hash")
        prev_hash = entry.hash
    return ChainCheck(True, count)
