"""The approval queue (PLAN.md, 4.8): a person approves every payout.

Every decision of a batch is queued with a review document: exactly what the
reviewer is shown (invoice, amounts, status, action, legal basis, bounds).
`decision_hash` is the hash of that document. To approve, the reviewer quotes
the hash and the amount they saw; if the stored decision changed since, the
hashes differ and the approval is refused. So an approval covers only what a
person actually looked at.

Only `approve` creates an `ApprovedInstruction`, the thing Phase 9 pays out,
and only the approval route calls it (bound B8, tested). After a batch's kill
switch is set, nothing in it can be approved (bound B6; the executor checks
it again before each payout). A large release needs two different people
(bound B11); the first approval pays nothing.

Every function here runs inside the caller's transaction; the caller commits.
"""

import hashlib
import json
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from invoiceguard.auth import name_key
from invoiceguard.db.events import EventType, record
from invoiceguard.db.models import ApprovedInstruction, KillSwitch, QueueItem
from invoiceguard.domain import PurchaseInvoice
from invoiceguard.policy import Decision

PENDING, APPROVED, REJECTED, NO_PAYOUT = "pending", "approved", "rejected", "no_payout"
DECIDED = frozenset({APPROVED, REJECTED})


class NotFound(LookupError):
    """No such queue item."""


class Refused(RuntimeError):
    """The request is valid but not allowed now (kill switch, stale, already decided)."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def same_person(a: str, b: str) -> bool:
    """Account names are unique in this same sense (auth.py), so same name, same person."""
    return name_key(a) == name_key(b)


def review_document(batch: int, arm: str, d: Decision, inv: PurchaseInvoice) -> dict[str, Any]:
    """Exactly what the reviewer sees for one decision, as plain JSON."""
    return {
        "batch": batch,
        "arm": arm,
        "invoice_id": d.invoice_id,
        "vendor_id": inv.vendor_id,
        "supplier_gstin": inv.supplier_gstin,
        "invoice_number": inv.invoice_number,
        "invoice_date": inv.invoice_date.isoformat(),
        "total_paise": inv.total_paise,
        "taxable_paise": inv.taxable_paise,
        "tax_paise": inv.tax_paise,
        "status": d.status.value,
        "action": d.action.value,
        "release_paise": d.release_paise,
        "hold_paise": d.hold_paise,
        "hold_review_by": d.hold_review_by.isoformat() if d.hold_review_by else None,
        "legal_basis": d.legal_basis,
        "note": d.note,
        "bounds": list(d.bounds),
    }


def document_hash(document: dict[str, Any]) -> str:
    text = json.dumps(document, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def enqueue(
    session: Session,
    batch: int,
    arm: str,
    decisions: Iterable[Decision],
    invoices: Iterable[PurchaseInvoice],
) -> int:
    """Queue a batch's decisions; returns how many wait for approval.

    A decision that moves money is `pending`; BLOCK, ESCALATE and anything
    releasing ₹0 is `no_payout` (shown, never approvable). Re-running a batch
    replaces items nobody has decided yet; approved or rejected items are kept
    as they are.
    """
    by_id = {inv.invoice_id: inv for inv in invoices}
    existing = {q.invoice_id: q for q in session.scalars(select(QueueItem).filter_by(batch=batch))}
    pending = 0
    for d in decisions:
        inv = by_id[d.invoice_id]
        doc = review_document(batch, arm, d, inv)
        state = PENDING if d.release_paise > 0 else NO_PAYOUT
        item = existing.get(d.invoice_id)
        if item is not None and item.state in DECIDED:
            continue
        if item is None:
            item = QueueItem(batch=batch, invoice_id=d.invoice_id)
            session.add(item)
        item.vendor_id = inv.vendor_id
        item.action = d.action.value
        item.release_paise = d.release_paise
        item.state = state
        item.document = doc
        new_hash = document_hash(doc)
        if item.decision_hash != new_hash:  # a first approval covered the old decision only
            item.first_approver = item.first_approved_at = None
        item.decision_hash = new_hash
        pending += state == PENDING
    session.flush()
    return pending


def batch_queue(session: Session, batch: int) -> list[QueueItem]:
    return list(session.scalars(select(QueueItem).filter_by(batch=batch).order_by(QueueItem.id)))


def kill_switch(session: Session, batch: int) -> KillSwitch | None:
    return session.get(KillSwitch, batch)


def set_kill_switch(session: Session, batch: int, *, set_by: str, reason: str) -> KillSwitch:
    """Stop all approvals and payouts for a batch. Setting it again changes nothing."""
    current = kill_switch(session, batch)
    if current is not None:
        return current
    switch = KillSwitch(batch=batch, set_by=set_by, reason=reason, set_at=_now())
    session.add(switch)
    record(session, EventType.KILL_SWITCH, batch=batch, set_by=set_by, reason=reason)
    session.flush()
    return switch


def _open_item(session: Session, item_id: int, decision_hash: str) -> QueueItem:
    item = session.get(QueueItem, item_id)
    if item is None:
        raise NotFound(f"no queue item {item_id}")
    if item.state != PENDING:
        raise Refused(f"item {item_id} is {item.state}, not pending")
    if document_hash(item.document) != item.decision_hash:
        raise Refused(f"item {item_id}: the stored document does not match its hash")
    if decision_hash != item.decision_hash:
        raise Refused(f"item {item_id} changed since it was shown; reload and review again")
    return item


def approve(
    session: Session,
    item_id: int,
    *,
    approver: str,
    decision_hash: str,
    release_paise: int,
    second_approval_above: int,
) -> ApprovedInstruction | None:
    """A person approves the exact decision and amount they were shown.

    Above `second_approval_above` paise the first approval is only recorded and
    None is returned: a different person must approve too (bound B11).
    """
    item = _open_item(session, item_id, decision_hash)
    if kill_switch(session, item.batch) is not None:
        raise Refused(f"batch {item.batch} is stopped by its kill switch")
    if release_paise != item.release_paise:
        raise Refused(
            f"item {item_id}: approved amount {release_paise} is not the "
            f"amount shown ({item.release_paise})"
        )
    now = _now()
    if release_paise > second_approval_above:
        if item.first_approver is None:
            item.first_approver, item.first_approved_at = approver, now
            record(
                session,
                EventType.FIRST_APPROVED,
                batch=item.batch,
                invoice_id=item.invoice_id,
                approver=approver,
                release_paise=item.release_paise,
                decision_hash=item.decision_hash,
                document=item.document,
            )
            session.flush()
            return None
        if same_person(item.first_approver, approver):
            raise Refused(
                f"{approver} already approved this; a payment this large needs another person"
            )
    item.state, item.decided_by, item.decided_at = APPROVED, approver, now
    instruction = ApprovedInstruction(
        queue_item_id=item.id,
        batch=item.batch,
        invoice_id=item.invoice_id,
        vendor_id=item.vendor_id,
        amount_paise=item.release_paise,
        decision_hash=item.decision_hash,
        approver=approver,
        approved_at=now,
    )
    session.add(instruction)
    record(
        session,
        EventType.APPROVED,
        batch=item.batch,
        invoice_id=item.invoice_id,
        approver=approver,
        release_paise=item.release_paise,
        decision_hash=item.decision_hash,
        document=item.document,
    )
    session.flush()
    return instruction


def reject(
    session: Session, item_id: int, *, approver: str, decision_hash: str, reason: str
) -> QueueItem:
    """A person refuses a payout; nothing is paid for it in this batch.

    Allowed after the kill switch: a rejection moves no money.
    """
    item = _open_item(session, item_id, decision_hash)
    item.state, item.decided_by, item.decided_at = REJECTED, approver, _now()
    record(
        session,
        EventType.REJECTED,
        batch=item.batch,
        invoice_id=item.invoice_id,
        approver=approver,
        reason=reason,
        decision_hash=item.decision_hash,
    )
    session.flush()
    return item
