"""Next month's look at held GST (Phase 14).

When a batch is paid, some GST stays held because the credit was not safe. A
follow-up asks again with a later GSTR-2B. It is deliberately **just another
batch**: only the invoices with GST still held, with what we already paid counted
as prior payouts. The same matcher, policy, bounds, approval queue, executor and
audit log then handle it, so held GST has no shortcut of its own:

- fixed by the supplier: MATCHED, and the outstanding amount (the held GST) waits
  for a person's approval;
- not fixed: held again, or sent to a person once the review date passes (B10).

The first follow-up of batch 1 is batch 101, the next 102.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from invoiceguard.approval import queue
from invoiceguard.data_gen.files import BatchData, batch_dir, load_batch, write_batch
from invoiceguard.data_gen.followup import a_month_later
from invoiceguard.db.models import AuditEvent, Payout, QueueItem
from invoiceguard.domain import Action, PriorPayout, PurchaseInvoice
from invoiceguard.evaluation.arms import ARM_RULES_ONLY, rules_only
from invoiceguard.guards import assert_made_up
from invoiceguard.payouts.states import CONFIRMED
from invoiceguard.pipeline import BatchRecord, run_batch
from invoiceguard.review_data import row_roles
from invoiceguard.settings import AppSettings

FOLLOW_UPS = 100  # batch 1's follow-ups are 101 to 199


class NothingToFollowUp(RuntimeError):
    """No held GST is ready to look at again."""


def origin(batch: int) -> int:
    """The batch a follow-up belongs to; a first-time batch belongs to itself."""
    return batch // FOLLOW_UPS if batch > FOLLOW_UPS else batch


def _family(session: Session, batch: int) -> list[QueueItem]:
    items = session.scalars(select(QueueItem).order_by(QueueItem.batch, QueueItem.id))
    return [q for q in items if origin(q.batch) == batch]


def _still_held(q: QueueItem, confirmed: set[tuple[int, str]]) -> bool:
    """GST is held and nothing about the invoice is still in motion."""
    if not q.document["hold_paise"]:
        return False
    if q.state == queue.APPROVED:
        return (q.batch, q.invoice_id) in confirmed
    return q.state == queue.NO_PAYOUT and q.action == Action.RELEASE_WITH_GST_HOLD


def _used_rows(session: Session, settled: Iterable[QueueItem]) -> set[str]:
    """GSTR-2B rows that already back a settled invoice, so none is counted twice."""
    events: dict[tuple[object, object], list[AuditEvent]] = defaultdict(list)
    for e in session.scalars(select(AuditEvent).order_by(AuditEvent.id)):
        events[e.inputs.get("batch"), e.inputs.get("invoice_id")].append(e)
    return {
        row
        for q in settled
        for row, role in row_roles(events[q.batch, q.invoice_id]).items()
        if role != "considered"
    }


def _next_number(session: Session, root: Path, batch: int) -> int:
    taken = {q.batch for q in _family(session, batch)}
    number = batch * FOLLOW_UPS + 1
    while number in taken or batch_dir(root, number).exists():
        number += 1
    if origin(number) != batch:
        raise NothingToFollowUp(f"batch {batch} has used all its follow-up numbers")
    return number


def held_invoices(session: Session, root: Path, batch: int) -> BatchData:
    """The invoices whose GST is still held, as a new batch, before any newer GSTR-2B."""
    if queue.kill_switch(session, batch) is not None:
        raise NothingToFollowUp(f"batch {batch} was stopped")
    latest: dict[str, QueueItem] = {}
    for q in _family(session, batch):
        latest[q.invoice_id] = q  # the family is in batch order, so the newest wins
    payouts = [
        p
        for p in session.scalars(select(Payout).filter_by(state=CONFIRMED).order_by(Payout.id))
        if origin(p.batch) == batch
    ]
    confirmed = {(p.batch, p.invoice_id) for p in payouts}
    held = {i: q for i, q in latest.items() if _still_held(q, confirmed)}
    if not held:
        raise NothingToFollowUp(f"batch {batch} has no paid invoice with GST still held")

    last = load_batch(root, max(q.batch for q in latest.values()))
    first = load_batch(root, batch)
    number = _next_number(session, root, batch)
    register: list[PurchaseInvoice] = [
        i.model_copy(update={"batch": number}) for i in first.register if i.invoice_id in held
    ]
    vendor_number = {i.invoice_id: (i.vendor_id, i.invoice_number) for i in register}
    ours = [
        PriorPayout(
            payout_id=p.idempotency_key,  # lets the executor see it is one of ours (B1)
            batch=number,
            vendor_id=vendor_number[p.invoice_id][0],
            invoice_number=vendor_number[p.invoice_id][1],
            amount_paise=p.amount_paise,
            paid_on=last.info.as_of,
        )
        for p in payouts
        if p.invoice_id in held
    ]
    used = _used_rows(session, (q for i, q in latest.items() if i not in held))
    return replace(
        last,
        info=last.info.model_copy(update={"batch": number}),
        register=register,
        gstr2b=[r for r in last.gstr2b if r.row_id not in used],
        prior_payouts=[p.model_copy(update={"batch": number}) for p in first.prior_payouts] + ours,
    )


def run_follow_up(
    factory: sessionmaker[Session], root: Path, batch: int, cfg: AppSettings
) -> tuple[int, BatchRecord]:
    """Check a batch's held GST against a later (made-up) GSTR-2B. Returns the new batch."""
    assert_made_up(root, "the follow-up makes up next month's GSTR-2B")
    if origin(batch) != batch:
        raise NothingToFollowUp(f"{batch} is itself a follow-up; use batch {origin(batch)}")
    with factory() as session:
        held = held_invoices(session, root, batch)
        statuses = {
            q.invoice_id: q.document["status"] for q in _family(session, batch)
        }  # latest wins
    data = a_month_later(held, statuses, seed=cfg.data_gen.seed)
    write_batch(root, data)
    return data.info.batch, run_batch(factory, data, cfg, ARM_RULES_ONLY, rules_only)
