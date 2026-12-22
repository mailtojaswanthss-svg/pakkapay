"""HTTP API for the approval queue (PLAN.md, 4.8).

Run it with `uv run fastapi dev` (the entrypoint is set in pyproject.toml) and
open http://127.0.0.1:8000 for the review screen (`ui/`, plain HTML and JavaScript
that only calls the routes below) or /docs for the routes. Batches are queued by `invoiceguard run`.

Only POST /decisions/{id}/approve, a named person's call (two people's for a
large payout, bound B11), can approve a
payout (bound B8). Nothing here pays: the executor does (Phase 9).
POST /webhooks/razorpayx takes RazorpayX's signed status updates.

Built for one reviewer on localhost: there is no login. The approver's name is
whatever the reviewer types; it is recorded, not checked.
"""

from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response, status
from fastapi import Path as PathParam
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from invoiceguard import review_data
from invoiceguard.approval import queue
from invoiceguard.config import PROJECT_ROOT, load_settings
from invoiceguard.data_gen.files import BatchData
from invoiceguard.db.audit import verify_chain, write_atomically
from invoiceguard.db.events import EventType, invoice_history
from invoiceguard.db.migrate import upgrade_to_head
from invoiceguard.db.models import ApprovedInstruction, AuditEvent, KillSwitch, Payout, QueueItem
from invoiceguard.db.session import make_engine, make_session_factory
from invoiceguard.domain import rupees
from invoiceguard.payouts import webhook
from invoiceguard.settings import EnvSettings

DISCLAIMER = (
    "Demo on synthetic data only. Not tax or legal advice. Nothing here pays anyone: "
    "a person approves every payout, and the executor pays it later."
)
DATA_DIR = PROJECT_ROOT / "data" / "synthetic" / "v2"
UI_DIR = Path(__file__).parent / "ui"
# Only our own files may run on the review screen, and no other site may frame it
# (a hidden frame could trick someone into clicking Approve).
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; base-uri 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}
SECOND_APPROVAL_ABOVE = rupees(load_settings().policy.second_approval_above)  # bound B11
API_DOCS = ("/docs", "/redoc")  # these load their own scripts from a CDN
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
    needs_second: bool  # above the two-person limit (bound B11)
    first_approver: str | None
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


class ApproveOut(BaseModel):
    item: ItemOut
    instruction: InstructionOut | None  # null: recorded, waiting for a second person


class PayoutOut(BaseModel):
    invoice_id: str
    amount_paise: int
    state: str
    gateway: str
    gateway_ref: str | None
    last_error: str | None
    updated_at: str


class EventOut(BaseModel):
    id: int
    timestamp: str
    actor: str
    action: str
    batch: int | None
    invoice_id: str | None
    outputs: dict[str, Any]


class AuditPage(BaseModel):
    events: list[EventOut]  # newest first
    next_before: int | None  # pass as `before` for the next page; null at the end


class ChainOut(BaseModel):
    ok: bool
    checked: int
    first_bad_id: int | None = None
    reason: str | None = None


class WebhookOut(BaseModel):
    outcome: str


class Health(BaseModel):
    status: str
    disclaimer: str


def _item(q: QueueItem) -> ItemOut:
    return ItemOut(
        id=q.id,
        state=q.state,
        decision_hash=q.decision_hash,
        document=q.document,
        needs_second=q.release_paise > SECOND_APPROVAL_ABOVE,
        first_approver=q.first_approver,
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


def _approved(session: Session, item_id: int, ins: ApprovedInstruction | None) -> ApproveOut:
    item = session.get(QueueItem, item_id)
    assert item is not None  # approve() just loaded it
    return ApproveOut(item=_item(item), instruction=_instruction(ins) if ins else None)


def _payout(p: Payout) -> PayoutOut:
    return PayoutOut(
        invoice_id=p.invoice_id,
        amount_paise=p.amount_paise,
        state=p.state,
        gateway=p.gateway,
        gateway_ref=p.gateway_ref,
        last_error=p.last_error,
        updated_at=p.updated_at,
    )


def _event(e: AuditEvent) -> EventOut:
    return EventOut(
        id=e.id,
        timestamp=e.timestamp,
        actor=e.actor,
        action=e.action,
        batch=e.inputs.get("batch"),
        invoice_id=e.inputs.get("invoice_id"),
        outputs=e.outputs,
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


async def raw_body(request: Request) -> bytes:
    """The body exactly as sent (the signature covers these bytes), up to a size limit."""
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > webhook.MAX_BODY_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "body too large")
    return body


def _write[T](factory: sessionmaker[Session], write: Callable[[Session], T]) -> T:
    """One transaction; a refused request becomes 404 or 409 and writes nothing."""
    try:
        return write_atomically(factory, write)
    except queue.NotFound as err:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(err)) from err
    except queue.Refused as err:
        raise HTTPException(status.HTTP_409_CONFLICT, str(err)) from err


def _webhook_secret() -> str:
    secret = EnvSettings().razorpayx_webhook_secret
    return secret.get_secret_value() if secret else ""


def create_app(
    db_url: str | None = None, webhook_secret: str | None = None, data_dir: Path = DATA_DIR
) -> FastAPI:
    secret = _webhook_secret() if webhook_secret is None else webhook_secret

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = make_engine(upgrade_to_head(db_url))
        app.state.sessions = make_session_factory(engine)
        yield
        engine.dispose()

    app = FastAPI(title="PakkaPay approval queue", description=DISCLAIMER, lifespan=lifespan)

    def _records(session: Session, batch: int) -> BatchData:
        """A queued batch's source files. Unqueued batches are refused, never read."""
        if session.scalar(select(QueueItem.id).filter_by(batch=batch).limit(1)) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"batch {batch} is not queued")
        try:
            return review_data.load_records(data_dir, batch)
        except review_data.RecordsUnavailable as err:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(err)) from err

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        if not request.url.path.startswith(API_DOCS):
            response.headers.update(SECURITY_HEADERS)
            response.headers["Cache-Control"] = "no-cache"  # money screens must not go stale
        return response

    @app.get("/health")
    def health() -> Health:
        return Health(status="ok", disclaimer=DISCLAIMER)

    @app.get("/batches")
    def list_batches(session: SessionDep) -> list[int]:
        """The batches that have been decided."""
        return list(session.scalars(select(QueueItem.batch).distinct().order_by(QueueItem.batch)))

    @app.get("/batches/{batch}/payouts")
    def read_payouts(batch: BatchNo, session: SessionDep) -> list[PayoutOut]:
        """What the executor did with each approved payout of a batch."""
        rows = session.scalars(select(Payout).filter_by(batch=batch).order_by(Payout.id))
        return [_payout(p) for p in rows]

    @app.get("/batches/{batch}/invoices/{invoice_id}/history")
    def read_history(batch: BatchNo, invoice_id: str, session: SessionDep) -> list[EventOut]:
        """Every audit event about one invoice, oldest first."""
        events = invoice_history(session, invoice_id)
        return [_event(e) for e in events if e.inputs.get("batch") == batch]

    @app.get("/batches/{batch}/context")
    def read_context(batch: BatchNo, session: SessionDep) -> review_data.ContextOut:
        """The batch's buyer, period and suppliers, with what each supplier has filed."""
        return review_data.context(_records(session, batch))

    @app.get("/batches/{batch}/invoices/{invoice_id}/evidence")
    def read_evidence(
        batch: BatchNo, invoice_id: str, session: SessionDep
    ) -> review_data.EvidenceOut:
        """An invoice's purchase-register line and the GSTR-2B rows it was compared with."""
        item = session.scalar(select(QueueItem).filter_by(batch=batch, invoice_id=invoice_id))
        if item is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"no invoice {invoice_id} in this batch")
        history = [
            e for e in invoice_history(session, invoice_id) if e.inputs.get("batch") == batch
        ]
        try:
            return review_data.evidence(_records(session, batch), item, history)
        except review_data.RecordsUnavailable as err:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(err)) from err

    @app.get("/audit/events")
    def read_events(
        session: SessionDep,
        batch: Annotated[int, Query(ge=1)],
        action: Annotated[list[EventType] | None, Query()] = None,
        before: Annotated[int | None, Query(ge=1)] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
    ) -> AuditPage:
        """A batch's audit events, newest first, optionally only some kinds."""
        query = select(AuditEvent).where(AuditEvent.inputs["batch"].as_integer() == batch)
        if action:
            query = query.where(AuditEvent.action.in_(action))
        if before is not None:
            query = query.where(AuditEvent.id < before)
        rows = list(session.scalars(query.order_by(AuditEvent.id.desc()).limit(limit + 1)))
        page = rows[:limit]
        return AuditPage(
            events=[_event(e) for e in page],
            next_before=page[-1].id if len(rows) > limit else None,
        )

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
    def approve(item_id: ItemId, body: ApproveIn, factory: FactoryDep) -> ApproveOut:
        """The only way to approve a payout: a named person, the hash and amount they saw.

        A large payout needs this call from two different people (bound B11).
        """
        return _write(
            factory,
            lambda s: _approved(
                s,
                item_id,
                queue.approve(
                    s,
                    item_id,
                    approver=body.approver,
                    decision_hash=body.decision_hash,
                    release_paise=body.release_paise,
                    second_approval_above=SECOND_APPROVAL_ABOVE,
                ),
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

    @app.post("/webhooks/razorpayx")
    def razorpayx_webhook(
        body: Annotated[bytes, Depends(raw_body)],
        factory: FactoryDep,
        signature: Annotated[str, Header(alias="X-Razorpay-Signature")],
        event_id: Annotated[str, Header(alias="x-razorpay-event-id", min_length=1, max_length=100)],
    ) -> WebhookOut:
        """A signed payout status update from RazorpayX. It can't approve or send a payout."""
        if not secret:  # not 2xx, so Razorpay keeps the event and tries again
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "webhook secret not set")
        try:
            webhook.check_signature(body, signature, secret)
            event = webhook.parse(body, event_id)
        except webhook.BadSignature as err:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "bad signature") from err
        except webhook.BadPayload as err:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(err)) from err
        return WebhookOut(outcome=_write(factory, lambda s: webhook.receive(s, event)))

    @app.get("/audit/verify")
    def audit_verify(session: SessionDep) -> ChainOut:
        check = verify_chain(session)
        return ChainOut(
            ok=check.ok, checked=check.checked, first_bad_id=check.first_bad_id, reason=check.reason
        )

    app.frontend("/", directory=UI_DIR)  # after the routes above, which always win
    return app


app = create_app()
