"""RazorpayX payout webhooks: signed, repeated, late, out of order, or forged.

The payout row is written directly, so these tests need no batch and stay fast.
"""

import hashlib
import hmac
import itertools
import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from invoiceguard.api import create_app
from invoiceguard.db.audit import verify_chain
from invoiceguard.db.models import (
    ApprovedInstruction,
    AuditEvent,
    LedgerPayout,
    Payout,
    QueueItem,
    WebhookEvent,
)
from invoiceguard.payouts.states import MONEY_OUT
from invoiceguard.payouts.webhook import MAX_BODY_BYTES

SECRET = "whsec-for-tests-only"
AMOUNT = 118_000
_numbers = itertools.count(1)


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestClient]:
    url = f"sqlite:///{(tmp_path_factory.mktemp('hook') / 'hook.db').as_posix()}"
    with TestClient(create_app(url, webhook_secret=SECRET)) as c:
        yield c


def sessions(c: TestClient) -> sessionmaker[Session]:
    f: sessionmaker[Session] = c.app.state.sessions  # type: ignore[attr-defined]
    return f


def new_payout(c: TestClient, state: str = "SENT", ref: str | None = "auto") -> str:
    """One approved payout already in `state`; returns its idempotency key."""
    n = next(_numbers)
    key = f"{n:032d}"
    common = {"batch": 1, "invoice_id": f"hook-{n}", "vendor_id": "V01"}
    with sessions(c)() as s:
        item = QueueItem(
            **common,
            action="RELEASE_FULL",
            release_paise=AMOUNT,
            state="approved",
            document={},
            decision_hash="0" * 64,
        )
        s.add(item)
        s.flush()
        ins = ApprovedInstruction(
            **common,
            queue_item_id=item.id,
            amount_paise=AMOUNT,
            decision_hash="0" * 64,
            approver="Owner",
            approved_at="2026-12-22",
        )
        s.add(ins)
        s.flush()
        s.add(
            Payout(
                **common,
                instruction_id=ins.id,
                amount_paise=AMOUNT,
                idempotency_key=key,
                state=state,
                gateway="razorpayx-test",
                gateway_ref=f"pout_{key}" if ref == "auto" else ref,
                attempts=1,
                updated_at="2026-12-22",
            )
        )
        s.commit()
    return key


def body(key: str, status: str, amount: object = AMOUNT, ref: str | None = None) -> bytes:
    entity = {
        "id": ref or f"pout_{key}",
        "entity": "payout",
        "amount": amount,
        "status": status,
        "reference_id": key,
    }
    doc = {
        "entity": "event",
        "event": f"payout.{status}",
        "contains": ["payout"],
        "payload": {"payout": {"entity": entity}},
    }
    return json.dumps(doc).encode()


def post(
    c: TestClient, raw: bytes, event_id: str | None = None, signature: str | None = None
) -> Any:
    signed = hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()
    headers = {
        "X-Razorpay-Signature": signed if signature is None else signature,
        "x-razorpay-event-id": event_id or f"evt-{next(_numbers)}",
    }
    return c.post("/webhooks/razorpayx", content=raw, headers=headers)


def payout(c: TestClient, key: str) -> Payout:
    with sessions(c)() as s:
        return s.scalars(select(Payout).filter_by(idempotency_key=key)).one()


def trail(c: TestClient, key: str) -> list[str]:
    with sessions(c)() as s:
        events = s.scalars(select(AuditEvent).order_by(AuditEvent.id))
        return [e.action for e in events if e.outputs.get("idempotency_key") == key]


def count(c: TestClient, model: type) -> int:
    with sessions(c)() as s:
        return s.scalar(select(func.count()).select_from(model)) or 0


# --- the point of it ------------------------------------------------------------------


def test_processed_confirms_and_a_later_reversal_is_not_missed(client: TestClient) -> None:
    key = new_payout(client)
    assert post(client, body(key, "processed")).json() == {"outcome": "applied"}
    assert payout(client, key).state == "CONFIRMED"
    assert post(client, body(key, "reversed")).json() == {"outcome": "applied"}
    p = payout(client, key)
    assert p.state == "REVERSED" and p.state not in MONEY_OUT  # the money came back
    assert trail(client, key) == ["payout_confirmed", "payout_reversed"]


def test_a_webhook_can_arrive_before_our_own_reply(client: TestClient) -> None:
    """The create call's answer was lost, but Razorpay's webhook tells us it was paid."""
    key = new_payout(client, state="SUBMITTING", ref=None)
    post(client, body(key, "processed"))
    p = payout(client, key)
    assert p.state == "CONFIRMED" and p.gateway_ref == f"pout_{key}"
    assert trail(client, key) == ["payout_sent", "payout_confirmed"]


# --- repeated and out of order ----------------------------------------------------------


def test_the_same_event_twice_is_applied_once(client: TestClient) -> None:
    key = new_payout(client)
    raw = body(key, "processed")
    assert post(client, raw, "evt-same").json() == {"outcome": "applied"}
    again = post(client, raw, "evt-same")
    assert again.status_code == 200 and again.json() == {"outcome": "duplicate"}
    replayed = post(client, raw, "evt-same-new-id")  # the event id is not signed
    assert replayed.json() == {"outcome": "no_change"}
    assert trail(client, key) == ["payout_confirmed"]


def test_the_same_event_delivered_at_once_is_applied_once(client: TestClient) -> None:
    key = new_payout(client)
    raw = body(key, "processed")
    with ThreadPoolExecutor(4) as pool:
        got = list(pool.map(lambda _: post(client, raw, "evt-parallel"), range(4)))
    assert [r.status_code for r in got] == [200] * 4
    assert sorted(r.json()["outcome"] for r in got) == ["applied"] + ["duplicate"] * 3
    assert trail(client, key) == ["payout_confirmed"]


@settings(
    max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(
    order=st.permutations(["queued", "initiated", "processed", "reversed"]),
    repeats=st.lists(st.integers(0, 3), max_size=4),
)
def test_any_order_with_a_reversal_ends_reversed(
    client: TestClient, order: list[str], repeats: list[int]
) -> None:
    """However Razorpay's events are shuffled or repeated, returned money is never 'paid'."""
    key = new_payout(client)
    for status in [*order, *(order[i] for i in repeats)]:
        assert post(client, body(key, status)).status_code == 200
    assert payout(client, key).state == "REVERSED"
    assert trail(client, key).count("payout_reversed") == 1


# --- answers that don't add up ------------------------------------------------------------


@pytest.mark.parametrize("state", ["REFUSED", "FAILED", "PENDING"])
def test_paid_when_we_think_it_was_not_goes_to_a_person(client: TestClient, state: str) -> None:
    key = new_payout(client, state=state, ref=None)
    post(client, body(key, "processed"))
    p = payout(client, key)
    assert p.state == "NEEDS_REVIEW" and p.state in MONEY_OUT


def test_a_wrong_amount_goes_to_a_person(client: TestClient) -> None:
    key = new_payout(client)
    post(client, body(key, "processed", amount=AMOUNT + 1))
    assert payout(client, key).state == "NEEDS_REVIEW"
    assert trail(client, key) == ["payout_needs_review"]


def test_payouts_and_events_that_are_not_ours_change_nothing(client: TestClient) -> None:
    key = new_payout(client)
    assert post(client, body("not-ours", "processed")).json() == {"outcome": "unknown_payout"}
    other = body(key, "processed", ref="pout_somebody_else")
    assert post(client, other).json() == {"outcome": "unknown_payout"}
    down = json.dumps({"event": "payout.downtime.started", "payload": {"payout.downtime": {}}})
    assert post(client, down.encode()).json() == {"outcome": "ignored"}
    assert payout(client, key).state == "SENT"


# --- forged, broken or unwanted requests ----------------------------------------------------


def test_a_bad_signature_changes_and_records_nothing(client: TestClient) -> None:
    key = new_payout(client)
    raw = body(key, "processed")
    good = hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()
    before = count(client, WebhookEvent)
    for signature in ("", "0" * 64, good[:-1], good.upper()):
        assert post(client, raw, signature=signature).status_code == 401
    assert post(client, body(key, "reversed"), signature=good).status_code == 401  # body swapped
    headers = {"X-Razorpay-Signature": "é".encode(), "x-razorpay-event-id": "evt-accent"}
    assert client.post("/webhooks/razorpayx", content=raw, headers=headers).status_code == 401
    assert payout(client, key).state == "SENT"
    assert count(client, WebhookEvent) == before


@pytest.mark.parametrize(
    "raw",
    [
        b"not json",
        b"[]",
        b'{"event": "payout.processed"}',
        b'{"event": "payout.processed", "payload": {"payout": {"entity": {}}}}',
        body("k", "processed", amount="118000"),
        body("k", "processed", amount=1180.5),
    ],
)
def test_a_signed_but_unreadable_body_is_refused(client: TestClient, raw: bytes) -> None:
    assert post(client, raw).status_code == 400


def test_an_oversized_body_is_refused(client: TestClient) -> None:
    assert post(client, b" " * (MAX_BODY_BYTES + 1)).status_code == 413


def test_without_a_secret_every_webhook_is_turned_away(tmp_path: Path) -> None:
    """An empty secret must never mean 'any signature made with an empty key'."""
    raw = body("k", "processed")
    signed = hmac.new(b"", raw, hashlib.sha256).hexdigest()
    url = f"sqlite:///{(tmp_path / 'nosecret.db').as_posix()}"
    with TestClient(create_app(url, webhook_secret="")) as c:
        assert post(c, raw, signature=signed).status_code == 503


def test_a_webhook_never_approves_or_pays_and_the_chain_holds(client: TestClient) -> None:
    key = new_payout(client)
    approved, paid = count(client, ApprovedInstruction), count(client, LedgerPayout)
    for status in ("processed", "reversed", "failed"):
        post(client, body(key, status))
    assert count(client, ApprovedInstruction) == approved
    assert count(client, LedgerPayout) == paid
    with sessions(client)() as s:
        assert verify_chain(s).ok
