from collections.abc import Iterator
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DatabaseError
from sqlalchemy.orm import Session

from invoiceguard.db.audit import GENESIS_HASH, append_event, verify_chain
from invoiceguard.db.models import Invoice
from invoiceguard.db.session import init_db, make_engine, make_session_factory


@pytest.fixture
def session() -> Iterator[Session]:
    engine = make_engine("sqlite://")
    init_db(engine)
    with make_session_factory(engine)() as s:
        yield s


def _fill(session: Session, n: int = 3) -> None:
    for i in range(n):
        append_event(session, "system", "invoice_received", {"invoice_id": f"INV{i}"}, {"ok": True})
    session.commit()


def test_events_form_a_chain(session: Session) -> None:
    _fill(session)
    result = verify_chain(session)
    assert result.ok and result.checked == 3


def test_first_event_points_to_genesis(session: Session) -> None:
    first = append_event(session, "agent", "create_approval_request", {"invoice_id": "X"})
    assert first.prev_hash == GENESIS_HASH


def test_unknown_actor_is_rejected(session: Session) -> None:
    with pytest.raises(ValueError):
        append_event(session, "admin", "approve")


@pytest.mark.parametrize(
    "statement",
    ["UPDATE audit_log SET action = 'approved' WHERE id = 1", "DELETE FROM audit_log WHERE id = 1"],
)
def test_database_blocks_update_and_delete(session: Session, statement: str) -> None:
    _fill(session)
    with pytest.raises(DatabaseError, match="append-only"):
        session.execute(text(statement))
    session.rollback()
    assert verify_chain(session).ok


def test_tampering_that_bypasses_triggers_is_detected(session: Session) -> None:
    _fill(session)
    session.execute(text("DROP TRIGGER audit_log_no_update"))
    session.execute(text("UPDATE audit_log SET outputs = '{\"ok\": false}' WHERE id = 2"))
    session.commit()
    result = verify_chain(session)
    assert not result.ok
    assert result.first_bad_id == 2


def test_forked_chain_is_rejected(session: Session) -> None:
    from sqlalchemy.exc import IntegrityError

    from invoiceguard.db.models import AuditEvent

    first = append_event(session, "system", "a")
    session.commit()
    fork = AuditEvent(
        timestamp="t",
        actor="system",
        action="b",
        inputs={},
        outputs={},
        prev_hash=first.prev_hash,
        hash="f" * 64,
    )
    session.add(fork)
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_quantities_and_rates_keep_all_decimals(session: Session) -> None:
    from invoiceguard.db.models import LineItem

    session.add(Invoice(id="I2"))
    session.add(
        LineItem(
            invoice_id="I2",
            description="Tea",
            hsn_sac="0902",
            quantity=Decimal("0.125"),
            unit_price=Decimal("12.345"),
            tax_rate=Decimal("5"),
            amount=Decimal("1.54"),
        )
    )
    session.commit()
    line = session.query(LineItem).filter_by(invoice_id="I2").one()
    assert line.quantity == Decimal("0.125")
    assert line.unit_price == Decimal("12.345")


def test_money_is_exact(session: Session) -> None:
    session.add(Invoice(id="I1", subtotal=Decimal("100000.10"), cgst=Decimal("9000.01")))
    session.commit()
    stored = session.get(Invoice, "I1")
    assert stored is not None
    assert stored.subtotal == Decimal("100000.10")
    assert stored.cgst == Decimal("9000.01")
