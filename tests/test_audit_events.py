"""Phase 7: typed audit events, and two writers appending at once.

The race tests use a file database, because an in-memory SQLite database is
private to one connection and can't show two writers.
"""

import threading
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import Engine, func, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session, sessionmaker

from invoiceguard.db import audit
from invoiceguard.db.audit import (
    AuditWriteFailed,
    append_event,
    verify_chain,
    write_atomically,
)
from invoiceguard.db.events import SCHEMAS, EventType, invoice_history, record
from invoiceguard.db.models import AuditEvent
from invoiceguard.db.session import init_db, make_engine, make_session_factory


@pytest.fixture
def session() -> Iterator[Session]:
    engine = make_engine("sqlite://")
    init_db(engine)
    with make_session_factory(engine)() as s:
        yield s


@pytest.fixture
def file_engine(tmp_path: Path) -> Iterator[Engine]:
    engine = make_engine(f"sqlite:///{(tmp_path / 'audit.db').as_posix()}")
    init_db(engine)
    yield engine
    engine.dispose()


def _count(factory: sessionmaker[Session]) -> int:
    with factory() as s:
        return s.scalar(select(func.count()).select_from(AuditEvent)) or 0


def _decided(**over: object) -> dict[str, object]:
    fields: dict[str, object] = {
        "status": "MATCHED",
        "action": "RELEASE_FULL",
        "hold_paise": 0,
        "release_paise": 118_000,
        "legal_basis": "s.16(2)(aa)",
        "note": "",
        "bounds": [],
        "hold_review_by": None,
    }
    return fields | over


# --- the event types --------------------------------------------------------------


def test_every_event_type_has_a_schema_and_a_known_actor() -> None:
    assert set(SCHEMAS) == set(EventType)
    assert {actor for actor, _ in SCHEMAS.values()} <= audit.ACTORS
    # Only a person approves, rejects or stops payouts; only the model proposes.
    humans = {e for e, (actor, _) in SCHEMAS.items() if actor == "human"}
    assert humans == {
        EventType.FIRST_APPROVED,
        EventType.APPROVED,
        EventType.REJECTED,
        EventType.KILL_SWITCH,
    }
    assert SCHEMAS[EventType.RESOLVER_PROPOSED][0] == "agent"


def test_a_recorded_event_joins_the_chain_with_its_fixed_actor(session: Session) -> None:
    e = record(session, EventType.DECIDED, batch=1, invoice_id="b1-i0001", **_decided())
    session.commit()
    assert (e.actor, e.action) == ("system", "decided")
    assert e.inputs == {"batch": 1, "invoice_id": "b1-i0001"}
    assert e.outputs["release_paise"] == 118_000
    assert verify_chain(session).ok


def test_dates_are_stored_as_text_and_still_verify(session: Session) -> None:
    review = date(2026, 5, 30)
    e = record(
        session,
        EventType.DECIDED,
        batch=1,
        invoice_id="b1-i0002",
        **_decided(action="RELEASE_WITH_GST_HOLD", hold_paise=18_000, hold_review_by=review),
    )
    session.commit()
    assert e.outputs["hold_review_by"] == "2026-05-30"
    assert verify_chain(session).ok


@pytest.mark.parametrize(
    "bad",
    [
        _decided(release_paise=-1),  # negative money
        _decided(relase_paise=5),  # a typo'd extra field
        {k: v for k, v in _decided().items() if k != "action"},  # a missing field
    ],
    ids=["negative", "typo", "missing"],
)
def test_a_bad_event_is_refused_and_nothing_is_written(
    session: Session, bad: dict[str, object]
) -> None:
    with pytest.raises(ValidationError):
        record(session, EventType.DECIDED, batch=1, invoice_id="b1-i0001", **bad)
    session.commit()
    assert verify_chain(session).checked == 0


def test_an_approval_must_name_the_approver(session: Session) -> None:
    with pytest.raises(ValidationError):
        record(
            session,
            EventType.APPROVED,
            batch=1,
            approver="",
            release_paise=1,
            decision_hash="h",
            document={},
        )
    e = record(
        session,
        EventType.APPROVED,
        batch=1,
        approver="owner",
        release_paise=1,
        decision_hash="h",
        document={},
    )
    assert e.actor == "human"


def test_a_payout_intent_must_move_some_money(session: Session) -> None:
    with pytest.raises(ValidationError):
        record(
            session,
            EventType.PAYOUT_INTENT,
            batch=1,
            idempotency_key="k",
            vendor_id="V1",
            amount_paise=0,
        )


def test_invoice_history_is_one_invoice_oldest_first(session: Session) -> None:
    record(
        session,
        EventType.BATCH_STARTED,
        batch=1,
        arm="rules_only",
        as_of=date(2026, 1, 1),
        invoices=2,
    )
    for inv in ("A", "B"):
        record(
            session,
            EventType.MATCHED,
            batch=1,
            invoice_id=inv,
            status="MATCHED",
            reasons=[],
            row_ids=["R"],
            candidate_row_ids=[],
        )
    record(session, EventType.DECIDED, batch=1, invoice_id="A", **_decided())
    session.commit()
    assert [e.action for e in invoice_history(session, "A")] == ["matched", "decided"]
    assert [e.action for e in invoice_history(session, "B")] == ["matched"]
    assert invoice_history(session, "C") == []


# --- two writers --------------------------------------------------------------------


def test_two_writers_on_the_same_end_cannot_fork_the_chain(file_engine: Engine) -> None:
    factory = make_session_factory(file_engine)
    with factory() as s:
        stale_end = append_event(s, "system", "first").hash
        s.commit()
    # Writer A extends the chain. Writer B read the end before A did and now
    # writes after the same event. (SQLite's file lock usually stops B even
    # earlier; the unique prev_hash is the guard that holds on any database.)
    with factory() as a:
        append_event(a, "system", "from_a")
        a.commit()
    with factory() as b:
        ts = "2026-01-01T00:00:00+00:00"
        b.add(
            AuditEvent(
                timestamp=ts,
                actor="system",
                action="from_b",
                inputs={},
                outputs={},
                prev_hash=stale_end,
                hash=audit._event_hash(ts, "system", "from_b", {}, {}, stale_end),
            )
        )
        with pytest.raises(IntegrityError):
            b.commit()
    with factory() as s:
        check = verify_chain(s)
    assert check.ok and check.checked == 2


def test_many_writers_at_once_all_land_on_one_chain(file_engine: Engine) -> None:
    factory = make_session_factory(file_engine)
    threads, per_thread = 8, 25
    errors: list[BaseException] = []

    def work(t: int) -> None:
        try:
            for i in range(per_thread):

                def one(s: Session, i: int = i) -> AuditEvent:
                    return append_event(s, "system", f"t{t}-e{i}")

                write_atomically(factory, one)
        except BaseException as err:  # noqa: BLE001 - reported by the assertion below
            errors.append(err)

    pool = [threading.Thread(target=work, args=(t,)) for t in range(threads)]
    for th in pool:
        th.start()
    for th in pool:
        th.join()

    assert errors == []
    with factory() as s:
        check = verify_chain(s)
        actions = list(s.scalars(select(AuditEvent.action)))
    assert check.ok and check.checked == threads * per_thread
    assert len(set(actions)) == threads * per_thread  # every event once, none lost


def test_a_batch_write_is_all_or_nothing(file_engine: Engine) -> None:
    factory = make_session_factory(file_engine)

    def half_then_crash(s: Session) -> None:
        append_event(s, "system", "one")
        append_event(s, "system", "two")
        raise RuntimeError("crash mid-batch")

    with pytest.raises(RuntimeError):
        write_atomically(factory, half_then_crash)
    assert _count(factory) == 0


def test_only_a_lost_race_is_retried(file_engine: Engine) -> None:
    factory = make_session_factory(file_engine)
    calls = 0

    def broken(s: Session) -> None:
        nonlocal calls
        calls += 1
        raise OperationalError("SELECT 1", {}, Exception("no such table: nowhere"))

    with pytest.raises(OperationalError):
        write_atomically(factory, broken)
    assert calls == 1


def test_always_losing_gives_up_and_writes_nothing(
    file_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("invoiceguard.db.audit.time.sleep", lambda _s: None)
    factory = make_session_factory(file_engine)
    calls = 0

    def loses(s: Session) -> None:
        nonlocal calls
        calls += 1
        append_event(s, "system", "never")
        raise OperationalError("INSERT", {}, Exception("database is locked"))

    with pytest.raises(AuditWriteFailed):
        write_atomically(factory, loses, attempts=3)
    assert calls == 3 and _count(factory) == 0
