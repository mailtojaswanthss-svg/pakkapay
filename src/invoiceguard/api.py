"""HTTP API: upload an invoice, read the reviews, record a person's decision.

Run it with `uv run fastapi dev` (the entrypoint is set in pyproject.toml) and
open http://127.0.0.1:8000/docs. Nothing here pays anyone, and only
POST /invoices/{id}/decision, a person's call, can approve an invoice (H5).

Built for one reviewer on localhost: there is no login, and uploads are
handled one at a time.
"""

import datetime as dt
import hashlib
import logging
import secrets
import threading
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, FastAPI, File, HTTPException, Request, UploadFile, status
from fastapi import Path as PathParam
from pydantic import BaseModel, StringConstraints
from sqlalchemy.orm import Session

from invoiceguard import store
from invoiceguard.config import PROJECT_ROOT, load_settings
from invoiceguard.db.audit import verify_chain
from invoiceguard.db.migrate import upgrade_to_head
from invoiceguard.db.session import make_engine, make_session_factory
from invoiceguard.llm.base import LLMProvider, provider_for
from invoiceguard.review import Reference, Review, reference_from_settings, review_file
from invoiceguard.settings import EnvSettings

log = logging.getLogger(__name__)

DISCLAIMER = (
    "Research prototype tested on synthetic data only. Not tax or legal advice. "
    "It never pays anything: a person makes every decision."
)
# Allowed file types and the bytes each must start with.
SIGNATURES = {
    ".pdf": b"%PDF-",
    ".png": b"\x89PNG\r\n\x1a\n",
    ".jpg": b"\xff\xd8\xff",
    ".jpeg": b"\xff\xd8\xff",
}
MAX_NAME = 120
InvoiceId = Annotated[str, PathParam(pattern=r"^UP-[0-9a-f]{10}$", description="Upload id")]


class Health(BaseModel):
    status: Literal["ok"]
    reference_data: str
    reference_invoices: int
    risk_model: bool
    second_reading: bool


class InvoiceSummary(BaseModel):
    id: str
    status: str
    file_name: str
    supplier_gstin: str | None
    number: str | None
    total: str | None
    risk: float | None
    errors: int
    warnings: int
    received_at: str


class DecisionIn(BaseModel):
    decision: Literal["approve", "reject", "needs_fix"]
    reviewer: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] | None = None


class DecisionOut(BaseModel):
    status: str
    reviewer: str | None
    decided_at: dt.datetime | None
    note: str | None


class AuditEventOut(BaseModel):
    id: int
    timestamp: str
    actor: str
    action: str
    inputs: dict[str, Any]
    outputs: dict[str, Any]
    hash: str


class InvoiceDetail(BaseModel):
    review: Review
    decision: DecisionOut | None
    audit: list[AuditEventOut]


class ChainOut(BaseModel):
    ok: bool
    checked: int
    first_bad_id: int | None = None
    reason: str | None = None


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.sessions() as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]


def _second_reader(path: Path) -> LLMProvider | None:
    """The local model only: an upload may be a real invoice, so it never goes to a cloud API."""
    env = EnvSettings()
    if not env.is_local_only:
        log.warning("second reading skipped: LLM_PROVIDER=%s is not local", env.llm_provider)
        return None
    return provider_for(path, env)


def _read_upload(file: UploadFile, max_mb: int) -> tuple[str, bytes]:
    """The file's suffix and bytes, after checking type, size and content."""
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in SIGNATURES:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Upload a PDF, PNG or JPG.")
    limit = max_mb * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, f"Files up to {max_mb} MB.")
    if not data:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The file is empty.")
    if not data.startswith(SIGNATURES[suffix]):
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, f"This file isn't really a {suffix} file."
        )
    return suffix, data


def _detail(session: Session, review: Review) -> InvoiceDetail:
    approval = store.decision_of(session, review.id)
    decision = None
    if approval is not None:
        decision = DecisionOut(
            status=approval.status,
            reviewer=approval.reviewer,
            decided_at=approval.decided_at,
            note=approval.note,
        )
    audit = [AuditEventOut(**event) for event in store.audit_trail(session, review.id)]
    return InvoiceDetail(review=review, decision=decision, audit=audit)


router = APIRouter(prefix="/invoices", tags=["invoices"])


@router.post("", status_code=status.HTTP_201_CREATED)
def upload_invoice(
    file: Annotated[UploadFile, File(description="Invoice as PDF, PNG or JPG")],
    request: Request,
    session: SessionDep,
) -> Review:
    """Read and check one invoice. The result waits for a person's decision."""
    state = request.app.state
    suffix, data = _read_upload(file, state.max_upload_mb)
    upload_id = f"UP-{secrets.token_hex(5)}"
    state.upload_dir.mkdir(parents=True, exist_ok=True)
    path = state.upload_dir / f"{upload_id}{suffix}"
    path.write_bytes(data)
    name = Path(file.filename or "invoice").name[:MAX_NAME]
    reader = _second_reader(path) if state.second_reading else None
    with state.lock:  # one OCR / LLM job at a time, and one writer for the audit chain
        try:
            review, checked = review_file(
                path,
                upload_id,
                name,
                hashlib.sha256(data).hexdigest(),
                state.reference,
                store.checked_uploads(session),
                reader,
            )
        except Exception:
            log.exception("could not review upload %s", upload_id)
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Could not read this file as an invoice."
            ) from None
        store.save_review(session, review, checked, path.name)
    return review


@router.get("")
def list_invoices(session: SessionDep) -> list[InvoiceSummary]:
    """Every upload, newest first."""
    return [InvoiceSummary(**row) for row in store.list_reviews(session)]


@router.get("/{invoice_id}")
def get_invoice(invoice_id: InvoiceId, session: SessionDep) -> InvoiceDetail:
    """The review, the decision so far and the audit trail."""
    review = store.load_review(session, invoice_id)
    if review is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such invoice.")
    return _detail(session, review)


@router.post("/{invoice_id}/decision")
def decide(
    invoice_id: InvoiceId, body: DecisionIn, request: Request, session: SessionDep
) -> InvoiceDetail:
    """A person's decision: approve, reject or send back for a fix.

    The only route, and the only code path, that can approve an invoice.
    """
    with request.app.state.lock:
        try:
            store.record_decision(session, invoice_id, body.decision, body.reviewer, body.note)
        except LookupError:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such invoice.") from None
        except store.NoteRequired as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
        except store.DecisionError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    review = store.load_review(session, invoice_id)
    if review is None:  # pragma: no cover - record_decision just found it
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such invoice.")
    return _detail(session, review)


def create_app(
    db_url: str | None = None,
    reference: Reference | None = None,
    upload_dir: Path | None = None,
    second_reading: bool | None = None,
) -> FastAPI:
    """The app. Arguments override settings.yaml and .env (the tests use them)."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        settings = load_settings()
        url = upgrade_to_head(db_url)  # create or upgrade the database schema
        app.state.sessions = make_session_factory(make_engine(url))
        app.state.reference = reference or reference_from_settings(settings)
        app.state.upload_dir = upload_dir or PROJECT_ROOT / settings.api.upload_dir
        app.state.max_upload_mb = settings.api.max_upload_mb
        app.state.second_reading = (
            settings.api.second_reading if second_reading is None else second_reading
        )
        app.state.lock = threading.Lock()
        yield

    app = FastAPI(title="InvoiceGuard", description=DISCLAIMER, lifespan=lifespan)
    app.include_router(router)

    @app.get("/health", tags=["system"])
    def health(request: Request) -> Health:
        state = request.app.state
        return Health(
            status="ok",
            reference_data=state.reference.data_dir.name,
            reference_invoices=len(state.reference.invoices),
            risk_model=state.reference.model is not None,
            second_reading=state.second_reading,
        )

    @app.get("/audit/verify", tags=["system"])
    def verify_audit(session: SessionDep) -> ChainOut:
        """Recompute the audit log's hash chain and report the first broken link."""
        check = verify_chain(session)
        return ChainOut(
            ok=check.ok,
            checked=check.checked,
            first_bad_id=check.first_bad_id,
            reason=check.reason,
        )

    return app


app = create_app()
