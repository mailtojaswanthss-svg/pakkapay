"""Saving reviews and decisions (SQLite through SQLAlchemy).

- `invoices`: one row per upload (header fields, file hash, current status);
- `approvals`: the reviewer's decision;
- `audit_log`: every review and every decision, hash-chained and append-only.
  The full review document is stored in its "invoice_reviewed" event, so what
  the reviewer was shown can't be edited afterwards.

`record_decision` is the only code that can set an invoice to approved, and
only the human decision route in api.py calls it (H5, tested in test_api.py).
"""

import datetime as dt
from typing import Any, Literal, cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from invoiceguard.db import models
from invoiceguard.db.audit import append_event
from invoiceguard.review import Review, Status, summary
from invoiceguard.rules.types import RuleInvoice

REVIEWED = "invoice_reviewed"
DECIDED = "human_decision"
Decision = Literal["approve", "reject", "needs_fix"]
DECISION_STATUS: dict[str, Status] = {
    "approve": "approved",
    "reject": "rejected",
    "needs_fix": "needs_fix",
}
FINAL: set[str] = {"approved", "rejected"}


class DecisionError(ValueError):
    """A decision that isn't allowed now; the message says why, in plain words."""


class NoteRequired(DecisionError):
    """Approving despite errors (or without any checks) needs a reason."""


def save_review(
    session: Session, review: Review, checked: RuleInvoice | None, source_file: str
) -> None:
    """Store a new review: invoice row, pending approval, audit event. Commits."""
    inv = checked
    session.add(
        models.Invoice(
            id=review.id,
            number=inv.number if inv else None,
            date=inv.date if inv else None,
            supplier_gstin=inv.supplier_gstin if inv else None,
            buyer_gstin=inv.buyer_gstin if inv else None,
            place_of_supply=inv.place_of_supply if inv else None,
            po_number=inv.po_number if inv else None,
            subtotal=inv.subtotal if inv else None,
            cgst=inv.cgst if inv else None,
            sgst=inv.sgst if inv else None,
            igst=inv.igst if inv else None,
            round_off=inv.round_off if inv else None,
            total=inv.total if inv else None,
            source_file=source_file,
            file_hash=review.file_hash,
            extraction_confidence={k: f.confidence for k, f in review.fields.items()},
            status=review.status,
        )
    )
    session.flush()  # the invoice row first: the approval row points at it
    session.add(models.Approval(invoice_id=review.id, status="pending"))
    append_event(
        session,
        "agent",
        REVIEWED,
        inputs={
            "invoice_id": review.id,
            "file_name": review.file_name,
            "file_hash": review.file_hash,
        },
        outputs={
            "review": review.model_dump(mode="json"),
            "checked": checked.model_dump(mode="json") if checked else None,
        },
    )
    session.commit()


def _events(session: Session, invoice_id: str) -> list[models.AuditEvent]:
    query = (
        select(models.AuditEvent)
        .where(models.AuditEvent.inputs["invoice_id"].as_string() == invoice_id)
        .order_by(models.AuditEvent.id)
    )
    return list(session.scalars(query))


def _reviewed_events(session: Session) -> list[models.AuditEvent]:
    query = (
        select(models.AuditEvent)
        .where(models.AuditEvent.action == REVIEWED)
        .order_by(models.AuditEvent.id)
    )
    return list(session.scalars(query))


def checked_uploads(session: Session) -> list[RuleInvoice]:
    """Earlier uploads the checks ran on, oldest first: history for the next upload."""
    return [
        RuleInvoice.model_validate(e.outputs["checked"])
        for e in _reviewed_events(session)
        if e.outputs.get("checked")
    ]


def load_review(session: Session, invoice_id: str) -> Review | None:
    """The review as shown to the reviewer, with the invoice's current status."""
    invoice = session.get(models.Invoice, invoice_id)
    if invoice is None:
        return None
    event = next((e for e in _events(session, invoice_id) if e.action == REVIEWED), None)
    if event is None:
        return None
    review = Review.model_validate(event.outputs["review"])
    review.status = cast(Status, invoice.status)  # only Status values are ever written
    return review


def list_reviews(session: Session) -> list[dict[str, Any]]:
    """Queue rows, newest first."""
    query = select(models.Invoice.id, models.Invoice.status)
    statuses = {row.id: row.status for row in session.execute(query)}
    rows = []
    for event in reversed(_reviewed_events(session)):
        review = Review.model_validate(event.outputs["review"])
        review.status = cast(Status, statuses.get(review.id, review.status))
        rows.append(summary(review) | {"received_at": event.timestamp})
    return rows


def decision_of(session: Session, invoice_id: str) -> models.Approval | None:
    query = select(models.Approval).where(models.Approval.invoice_id == invoice_id)
    return session.scalars(query).first()


def audit_trail(session: Session, invoice_id: str) -> list[dict[str, Any]]:
    """The audit events for one invoice, without the (large) review document."""
    return [
        {
            "id": e.id,
            "timestamp": e.timestamp,
            "actor": e.actor,
            "action": e.action,
            "inputs": e.inputs,
            "outputs": {k: v for k, v in e.outputs.items() if k not in ("review", "checked")},
            "hash": e.hash,
        }
        for e in _events(session, invoice_id)
    ]


def record_decision(
    session: Session, invoice_id: str, decision: Decision, reviewer: str, note: str | None
) -> None:
    """A human's decision. The only code path that can approve an invoice (H5). Commits.

    Approving needs a note when the checks found errors, or when they never ran
    because the invoice went to human extraction.
    """
    invoice = session.get(models.Invoice, invoice_id)
    review = load_review(session, invoice_id)
    approval = decision_of(session, invoice_id)
    if invoice is None or review is None or approval is None:
        raise LookupError(invoice_id)
    if invoice.status in FINAL:
        raise DecisionError(f"This invoice is already {invoice.status}; decisions are final.")
    errors = sum(f.severity == "error" for f in review.findings)
    unchecked = bool(review.needs_human_extraction)
    if decision == "approve" and (errors or unchecked) and not (note and note.strip()):
        why = f"{errors} error finding(s)" if errors else "no automatic checks"
        raise NoteRequired(f"Approving an invoice with {why} needs a note saying why.")
    status = DECISION_STATUS[decision]
    approval.status = status
    approval.reviewer = reviewer
    approval.decided_at = dt.datetime.now(dt.UTC).replace(tzinfo=None)
    approval.note = note
    invoice.status = status
    append_event(
        session,
        "human",
        DECIDED,
        inputs={"invoice_id": invoice_id, "reviewer": reviewer},
        outputs={"decision": status, "note": note, "errors_shown": errors},
    )
    session.commit()
