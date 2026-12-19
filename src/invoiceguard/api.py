"""HTTP API for the approval queue (PLAN.md, 4.8).

Run it with `uv run fastapi dev` (the entrypoint is set in pyproject.toml) and
open http://127.0.0.1:8000/docs. Batches are queued by `invoiceguard run`.

Only POST /decisions/{id}/approve, a named person's call, can approve a
payout (bound B8). Nothing here pays: the executor does (Phase 9).

Built for one reviewer on localhost: there is no login. The approver's name is
whatever the reviewer types; it is recorded, not checked.
"""

from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi import Path as PathParam
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy.orm import Session, sessionmaker

from invoiceguard.approval import queue
from invoiceguard.db.audit import verify_chain, write_atomically
from invoiceguard.db.migrate import upgrade_to_head
from invoiceguard.db.models import ApprovedInstruction, KillSwitch, QueueItem
from invoiceguard.db.session import make_engine, make_session_factory

DISCLAIMER = (
    "Demo on synthetic data only. Not tax or legal advice. Nothing here pays anyone: "
    "a person approves every payout, and the executor pays it later."
)
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
Hash = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
BatchNo = Annotated[int, PathParam(ge=1, description="Batch number")]
ItemId = Annotated[int, PathParam(ge=1, description="Queue item id")]


class ItemOut(BaseModel):
    id: int
    state: str
    decision_hash: str
    document: dict[str, Any]
    decided_by: str | None
    decided_at: str | None


class KillOut(BaseModel):
    batch: int
    set_by: str
    reason: str
    set_at: str


class QueueOut(BaseModel):
    batch: int
    kill_switch: KillOut | None
    pending: int
    items: list[ItemOut]


class ApproveIn(BaseModel):
    approver: Name
    decision_hash: Hash  # the hash shown with the item
    release_paise: int = Field(gt=0)  # the amount shown with the item


class RejectIn(BaseModel):
    approver: Name
    decision_hash: Hash
    reason: Reason


class KillIn(BaseModel):
    set_by: Name
    reason: Reason


class InstructionOut(BaseModel):
    id: int
    queue_item_id: int
    batch: int
    invoice_id: str
    vendor_id: str
    amount_paise: int
    approver: str
    approved_at: str


class ChainOut(BaseModel):
    ok: bool
    checked: int
    first_bad_id: int | None = None
    reason: str | None = None


class Health(BaseModel):
    status: str
    disclaimer: str


def _item(q: QueueItem) -> ItemOut:
    return ItemOut(
        id=q.id,
        state=q.state,
        decision_hash=q.decision_hash,
        document=q.document,
        decided_by=q.decided_by,
        decided_at=q.decided_at,
    )


def _kill(k: KillSwitch) -> KillOut:
    return KillOut(batch=k.batch, set_by=k.set_by, reason=k.reason, set_at=k.set_at)


def _instruction(i: ApprovedInstruction) -> InstructionOut:
    return InstructionOut(
        id=i.id,
        queue_item_id=i.queue_item_id,
        batch=i.batch,
        invoice_id=i.invoice_id,
        vendor_id=i.vendor_id,
        amount_paise=i.amount_paise,
        approver=i.approver,
        approved_at=i.approved_at,
    )


def get_factory(request: Request) -> sessionmaker[Session]:
    factory: sessionmaker[Session] = request.app.state.sessions
    return factory


def get_session(
    factory: Annotated[sessionmaker[Session], Depends(get_factory)],
) -> Iterator[Session]:
    with factory() as session:
        yield session


FactoryDep = Annotated[sessionmaker[Session], Depends(get_factory)]
SessionDep = Annotated[Session, Depends(get_session)]


def _write[T](factory: sessionmaker[Session], write: Callable[[Session], T]) -> T:
    """One transaction; a refused request becomes 404 or 409 and writes nothing."""
    try:
        return write_atomically(factory, write)
    except queue.NotFound as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(err)) from err
    except queue.Refused as err:
        raise HTTPException(status.HTTP_409_CONFLICT, str(err)) from err


def create_app(db_url: str | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = make_engine(upgrade_to_head(db_url))
        app.state.sessions = make_session_factory(engine)
        yield
        engine.dispose()

    app = FastAPI(title="InvoiceGuard approval queue", description=DISCLAIMER, lifespan=lifespan)

    @app.get("/health")
    def health() -> Health:
        return Health(status="ok", disclaimer=DISCLAIMER)

    @app.get("/batches/{batch}/queue")
    def read_queue(batch: BatchNo, session: SessionDep) -> QueueOut:
        """Every decision of a batch with its review document; `pending` ones need a person."""
        items = queue.batch_queue(session, batch)
        switch = queue.kill_switch(session, batch)
        return QueueOut(
            batch=batch,
            kill_switch=_kill(switch) if switch else None,
            pending=sum(1 for q in items if q.state == queue.PENDING),
            items=[_item(q) for q in items],
        )

    @app.post("/decisions/{item_id}/approve")
    def approve(item_id: ItemId, body: ApproveIn, factory: FactoryDep) -> InstructionOut:
        """The only way to approve a payout: a named person, the hash and amount they saw."""
        return _write(
            factory,
            lambda s: _instruction(
                queue.approve(
                    s,
                    item_id,
                    approver=body.approver,
                    decision_hash=body.decision_hash,
                    release_paise=body.release_paise,
                )
            ),
        )

    @app.post("/decisions/{item_id}/reject")
    def reject(item_id: ItemId, body: RejectIn, factory: FactoryDep) -> ItemOut:
        """Refuse a payout. Nothing is paid for that invoice in this batch."""
        return _write(
            factory,
            lambda s: _item(
                queue.reject(
                    s,
                    item_id,
                    approver=body.approver,
                    decision_hash=body.decision_hash,
                    reason=body.reason,
                )
            ),
        )

    @app.post("/batches/{batch}/kill")
    def kill(batch: BatchNo, body: KillIn, factory: FactoryDep) -> KillOut:
        """Stop the batch: no approval or payout after this. Setting it twice changes nothing."""
        return _write(
            factory,
            lambda s: _kill(
                queue.set_kill_switch(s, batch, set_by=body.set_by, reason=body.reason)
            ),
        )

    @app.get("/audit/verify")
    def audit_verify(session: SessionDep) -> ChainOut:
        check = verify_chain(session)
        return ChainOut(
            ok=check.ok, checked=check.checked, first_bad_id=check.first_bad_id, reason=check.reason
        )

    return app


app = create_app()
