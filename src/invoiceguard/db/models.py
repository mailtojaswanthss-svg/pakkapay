"""Database tables (PLAN_v1.md, Part D).

Money is stored as integer paise and read back as Decimal rupees, so sums are
exact. The audit_log table is append-only: SQLite triggers reject UPDATE and
DELETE, and each row carries a hash of the previous row (see db/audit.py).
"""

import datetime as dt
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    DDL,
    JSON,
    Boolean,
    Date,
    DateTime,
    Dialect,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

PAISE_PER_RUPEE = 100


class Money(TypeDecorator[Decimal]):
    """Stores rupees as integer paise."""

    impl = Integer
    cache_ok = True

    def process_bind_param(self, value: Decimal | None, dialect: Dialect) -> int | None:
        if value is None:
            return None
        return int((Decimal(value) * PAISE_PER_RUPEE).to_integral_value())

    def process_result_value(self, value: int | None, dialect: Dialect) -> Decimal | None:
        if value is None:
            return None
        return (Decimal(value) / PAISE_PER_RUPEE).quantize(Decimal("0.01"))


class ExactDecimal(TypeDecorator[Decimal]):
    """Stores any Decimal exactly as text (quantities and unit prices can have
    more than 2 decimals, e.g. 0.125 kg or a rate of 12.345)."""

    impl = String
    cache_ok = True

    def process_bind_param(self, value: Decimal | None, dialect: Dialect) -> str | None:
        return None if value is None else format(Decimal(value), "f")

    def process_result_value(self, value: str | None, dialect: Dialect) -> Decimal | None:
        return None if value is None else Decimal(value)


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSON, list[Any]: JSON}


class Supplier(Base):
    __tablename__ = "suppliers"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str]
    gstin: Mapped[str | None]
    state_code: Mapped[str] = mapped_column(String(2))
    typical_items: Mapped[list[Any]]
    price_profile: Mapped[dict[str, Any]]


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    number: Mapped[str]
    supplier_id: Mapped[str] = mapped_column(ForeignKey("suppliers.id"))
    date: Mapped[dt.date] = mapped_column(Date)
    valid_until: Mapped[dt.date] = mapped_column(Date)
    items: Mapped[list[Any]]
    total: Mapped[Decimal] = mapped_column(Money)


class Invoice(Base):
    __tablename__ = "invoices"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    supplier_id: Mapped[str | None] = mapped_column(ForeignKey("suppliers.id"))
    number: Mapped[str | None]
    date: Mapped[dt.date | None] = mapped_column(Date)
    supplier_gstin: Mapped[str | None]
    buyer_gstin: Mapped[str | None]
    place_of_supply: Mapped[str | None] = mapped_column(String(2))
    po_number: Mapped[str | None]
    subtotal: Mapped[Decimal | None] = mapped_column(Money)
    cgst: Mapped[Decimal | None] = mapped_column(Money)
    sgst: Mapped[Decimal | None] = mapped_column(Money)
    igst: Mapped[Decimal | None] = mapped_column(Money)
    round_off: Mapped[Decimal | None] = mapped_column(Money)
    total: Mapped[Decimal | None] = mapped_column(Money)
    source_file: Mapped[str | None]
    file_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    extraction_confidence: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String, default="received")

    line_items: Mapped[list["LineItem"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan"
    )


class LineItem(Base):
    __tablename__ = "line_items"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id"))
    description: Mapped[str]
    hsn_sac: Mapped[str | None]
    quantity: Mapped[Decimal] = mapped_column(ExactDecimal)
    unit_price: Mapped[Decimal] = mapped_column(ExactDecimal)
    tax_rate: Mapped[Decimal] = mapped_column(ExactDecimal)
    amount: Mapped[Decimal] = mapped_column(Money)

    invoice: Mapped[Invoice] = relationship(back_populates="line_items")


class BankTxn(Base):
    __tablename__ = "bank_txns"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    date: Mapped[dt.date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(Money)
    reference: Mapped[str]
    counterparty: Mapped[str]


class Match(Base):
    __tablename__ = "matches"
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id"), primary_key=True)
    po_id: Mapped[str | None] = mapped_column(ForeignKey("purchase_orders.id"))
    bank_txn_id: Mapped[str | None] = mapped_column(ForeignKey("bank_txns.id"))
    po_score: Mapped[float | None]
    payment_score: Mapped[float | None]


class Finding(Base):
    __tablename__ = "findings"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id"), index=True)
    code: Mapped[str]
    severity: Mapped[str]  # info | warn | error
    message: Mapped[str] = mapped_column(Text)
    evidence: Mapped[dict[str, Any]]
    source: Mapped[str]  # rule | model


class RiskScore(Base):
    __tablename__ = "risk_scores"
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id"), primary_key=True)
    model_version: Mapped[str] = mapped_column(primary_key=True)
    probability: Mapped[float]
    top_features: Mapped[list[Any]]


class Explanation(Base):
    __tablename__ = "explanations"
    finding_id: Mapped[int] = mapped_column(ForeignKey("findings.id"), primary_key=True)
    text: Mapped[str] = mapped_column(Text)
    citation_doc: Mapped[str | None]
    citation_section: Mapped[str | None]
    citation_passage: Mapped[str | None] = mapped_column(Text)


class Approval(Base):
    __tablename__ = "approvals"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id"), index=True)
    status: Mapped[str] = mapped_column(default="pending")  # pending|approved|rejected|needs_fix
    reviewer: Mapped[str | None]
    decided_at: Mapped[dt.datetime | None] = mapped_column(DateTime)
    note: Mapped[str | None] = mapped_column(Text)


class AuditEvent(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    timestamp: Mapped[str]  # ISO 8601 UTC, kept as text so the hash is stable
    actor: Mapped[str]  # agent | human | system
    action: Mapped[str]
    inputs: Mapped[dict[str, Any]]
    outputs: Mapped[dict[str, Any]]
    # Unique prev_hash: two writers appending at once can't both extend the
    # same event, so the chain can't silently fork.
    prev_hash: Mapped[str] = mapped_column(String(64), unique=True)
    hash: Mapped[str] = mapped_column(String(64), unique=True)


class QueueItem(Base):
    """One decision waiting for a person (PLAN.md, 4.8; added in Phase 8).

    `document` is exactly what the reviewer is shown; `decision_hash` is its
    hash. An approval must quote that hash, so it covers only what was seen.
    """

    __tablename__ = "approval_queue"
    __table_args__ = (UniqueConstraint("batch", "invoice_id"),)
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    batch: Mapped[int] = mapped_column(Integer, index=True)
    invoice_id: Mapped[str]
    vendor_id: Mapped[str]
    action: Mapped[str]
    release_paise: Mapped[int] = mapped_column(Integer)
    state: Mapped[str]  # pending | approved | rejected | no_payout
    document: Mapped[dict[str, Any]]
    decision_hash: Mapped[str] = mapped_column(String(64))
    first_approver: Mapped[str | None]  # large payments only: one of two people (bound B11)
    first_approved_at: Mapped[str | None]  # ISO 8601 UTC
    decided_by: Mapped[str | None]
    decided_at: Mapped[str | None]  # ISO 8601 UTC


class ApprovedInstruction(Base):
    """A payout a person approved. Only the approval route creates one (bound B8)."""

    __tablename__ = "approved_instructions"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    queue_item_id: Mapped[int] = mapped_column(ForeignKey("approval_queue.id"), unique=True)
    batch: Mapped[int] = mapped_column(Integer, index=True)
    invoice_id: Mapped[str]
    vendor_id: Mapped[str]
    amount_paise: Mapped[int] = mapped_column(Integer)
    decision_hash: Mapped[str] = mapped_column(String(64))
    approver: Mapped[str]
    approved_at: Mapped[str]  # ISO 8601 UTC


class User(Base):
    """A person who can sign in (auth.py). Never deleted: the audit log names them."""

    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str]
    name_key: Mapped[str] = mapped_column(String, unique=True)  # ignores case and spacing
    role: Mapped[str]  # approver | viewer
    password_hash: Mapped[str | None]
    disabled: Mapped[bool] = mapped_column(Boolean)


class SignIn(Base):
    """One signed-in browser. Holds the token's hash, never the token."""

    __tablename__ = "sign_ins"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    expires_at: Mapped[str]  # ISO 8601 UTC


class KillSwitch(Base):
    """Set for a batch: no approval and no payout after it (bound B6)."""

    __tablename__ = "kill_switches"
    batch: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    set_by: Mapped[str]
    reason: Mapped[str] = mapped_column(Text)
    set_at: Mapped[str]  # ISO 8601 UTC


class Payout(Base):
    """The executor's record of one approved instruction (PLAN.md, 4.9; Phase 9).

    APPROVED -> SUBMITTING -> SENT -> CONFIRMED, or -> FAILED_RETRYABLE / PENDING
    (retried later with the same key), REFUSED (a bound failed at pay time),
    FAILED (no money left), REVERSED (the bank returned it, even after CONFIRMED)
    or NEEDS_REVIEW (money may have moved in a way nobody expected).
    """

    __tablename__ = "payouts"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    instruction_id: Mapped[int] = mapped_column(ForeignKey("approved_instructions.id"), unique=True)
    batch: Mapped[int] = mapped_column(Integer, index=True)
    invoice_id: Mapped[str]
    vendor_id: Mapped[str]
    amount_paise: Mapped[int] = mapped_column(Integer)
    idempotency_key: Mapped[str] = mapped_column(String(36), unique=True)
    state: Mapped[str]
    gateway: Mapped[str]
    gateway_ref: Mapped[str | None]
    gateway_status: Mapped[str | None]
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[str]  # ISO 8601 UTC


class WebhookEvent(Base):
    """One RazorpayX webhook, once per event id. The body is not kept: it has bank details."""

    __tablename__ = "webhook_events"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(100), unique=True)
    event: Mapped[str]
    gateway_ref: Mapped[str | None]
    status: Mapped[str | None]
    outcome: Mapped[str]  # applied | no_change | ignored | unknown_payout
    received_at: Mapped[str]  # ISO 8601 UTC


class LedgerPayout(Base):
    """The simulated payout system's own books (stands in for the bank side)."""

    __tablename__ = "sim_ledger"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    idempotency_key: Mapped[str] = mapped_column(String(36), unique=True)
    gateway_ref: Mapped[str] = mapped_column(String, unique=True)
    batch: Mapped[int] = mapped_column(Integer)
    invoice_id: Mapped[str]
    vendor_id: Mapped[str]
    amount_paise: Mapped[int] = mapped_column(Integer)
    status: Mapped[str]
    body_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[str]  # ISO 8601 UTC


class Label(Base):
    """Ground truth for synthetic invoices only."""

    __tablename__ = "labels"
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id"), primary_key=True)
    injected_error_types: Mapped[list[Any]]
    split: Mapped[str]  # train | val | test | heldout_type


for _op in ("UPDATE", "DELETE"):
    event.listen(
        AuditEvent.__table__,
        "after_create",
        DDL(
            f"CREATE TRIGGER audit_log_no_{_op.lower()} BEFORE {_op} ON audit_log "
            "BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;"
        ).execute_if(dialect="sqlite"),
    )
