"""Append-only, hash-chained audit log.

Every event stores the hash of the event before it, so editing or removing a
row in the database file breaks the chain and `verify_chain` reports where.
The database triggers stop edits through SQL; the chain catches edits made
some other way (for example, by changing the file directly).

Two writers: `append_event` reads the last event, then adds one after it. If
two writers read the same last event, the unique `prev_hash` column refuses the
second insert, so the chain can't fork. `write_atomically` turns that refusal
into a retry from the new end of the chain.
"""

import hashlib
import json
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session, sessionmaker

from invoiceguard.db.models import AuditEvent

GENESIS_HASH = "0" * 64
ACTORS = frozenset({"agent", "human", "system"})
WRITE_ATTEMPTS = 30
MAX_BACKOFF_SECONDS = 0.2


class AuditWriteFailed(RuntimeError):
    """Another writer kept winning the race; nothing from this write was saved."""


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


def _lost_race(err: Exception) -> bool:
    """True if another writer got there first (retry); False for any other error."""
    text = str(err)
    if isinstance(err, IntegrityError):
        raced = "audit_log" in text or "webhook_events" in text
        return raced and "UNIQUE" in text.upper()
    return "database is locked" in text


def write_atomically[T](
    factory: sessionmaker[Session],
    write: Callable[[Session], T],
    attempts: int = WRITE_ATTEMPTS,
) -> T:
    """Run `write` in its own transaction and commit it, all or nothing.

    If another writer extended the chain first, the whole write is rolled back
    and run again from the new end of the chain, after a short random wait.
    Any other error is raised at once.
    """
    last: Exception | None = None
    for attempt in range(attempts):
        with factory() as session:
            try:
                result = write(session)
                session.commit()
                return result
            except (IntegrityError, OperationalError) as err:
                session.rollback()
                if not _lost_race(err):
                    raise
                last = err
        time.sleep(random.uniform(0, min(MAX_BACKOFF_SECONDS, 0.005 * 2**attempt)))
    raise AuditWriteFailed(f"gave up after {attempts} attempts: {last}") from last
