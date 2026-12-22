"""Phase 9: the payout executor, the simulated ledger and the RazorpayX test gateway.

Bounds B6 (kill switch) and B7 (one key, one payout) are tested here, plus the
write-ahead record, resuming after a lost reply, an outage or a crash, and the
money bounds re-checked right before paying. Dev batch 1 only.
"""

import dataclasses
import json
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from invoiceguard.approval import queue
from invoiceguard.config import load_rate_table, load_settings
from invoiceguard.data_gen.files import BatchData, load_batch
from invoiceguard.data_gen.generate import generate_dataset
from invoiceguard.db.audit import write_atomically
from invoiceguard.db.models import ApprovedInstruction, AuditEvent, LedgerPayout, Payout, QueueItem
from invoiceguard.db.session import init_db, make_engine, make_session_factory
from invoiceguard.domain import PriorPayout
from invoiceguard.evaluation.arms import ARM_RULES_ONLY, rules_only
from invoiceguard.payouts.executor import execute_batch
from invoiceguard.payouts.gateway import (
    GatewayRejected,
    GatewayUnavailable,
    PayoutRequest,
    Result,
    idempotency_key,
)
from invoiceguard.payouts.ledger import Faults, SimulatedLedger
from invoiceguard.payouts.razorpayx import NotConfigured, RazorpayXGateway
from invoiceguard.pipeline import run_batch
from invoiceguard.policy import Rules
from invoiceguard.settings import EnvSettings

CFG = load_settings()
RULES = Rules.from_settings(CFG)


@pytest.fixture(scope="module")
def dataset(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("dataset")
    generate_dataset(CFG.data_gen, load_rate_table(), out)
    return out


@pytest.fixture
def data(dataset: Path) -> BatchData:
    return load_batch(dataset, 1)


@pytest.fixture
def factory(tmp_path: Path, data: BatchData) -> Iterator[sessionmaker[Session]]:
    engine: Engine = make_engine(f"sqlite:///{(tmp_path / 'pay.db').as_posix()}")
    init_db(engine)
    f = make_session_factory(engine)
    run_batch(f, data, CFG, ARM_RULES_ONLY, rules_only)  # queues batch 1
    yield f
    engine.dispose()


def approve(factory: sessionmaker[Session], n: int | None = None, *, above: int = 0) -> int:
    """Approve the first n pending items (all if None) over `above` paise. Returns how many."""
    with factory() as s:
        pending = [
            q
            for q in queue.batch_queue(s, 1)
            if q.state == queue.PENDING and q.release_paise > above
        ][:n]
        picks = [(q.id, q.decision_hash, q.release_paise) for q in pending]
    limit = Rules.from_settings(CFG).second_approval_above
    for item_id, h, amount in picks:
        for person in ("Owner", "Second") if amount > limit else ("Owner",):  # B11
            write_atomically(
                factory,
                lambda s, i=item_id, h=h, a=amount, who=person: queue.approve(
                    s,
                    i,
                    approver=who,
                    decision_hash=h,
                    release_paise=a,
                    second_approval_above=limit,
                ),
            )
    return len(picks)


def count(factory: sessionmaker[Session], model: type) -> int:
    with factory() as s:
        return s.scalar(select(func.count()).select_from(model)) or 0


def ledger_total(factory: sessionmaker[Session]) -> int:
    with factory() as s:
        return s.scalar(select(func.coalesce(func.sum(LedgerPayout.amount_paise), 0))) or 0


def approved_total(factory: sessionmaker[Session]) -> int:
    with factory() as s:
        return s.scalar(select(func.coalesce(func.sum(ApprovedInstruction.amount_paise), 0))) or 0


def actions(factory: sessionmaker[Session], action: str) -> list[AuditEvent]:
    with factory() as s:
        return list(s.scalars(select(AuditEvent).where(AuditEvent.action == action)))


def no_double_payment(factory: sessionmaker[Session]) -> None:
    """Every invoice is paid at most once, never more than approved."""
    with factory() as s:
        per_invoice = s.execute(
            select(LedgerPayout.invoice_id, func.count()).group_by(LedgerPayout.invoice_id)
        ).all()
    assert all(n == 1 for _, n in per_invoice)
    assert ledger_total(factory) <= approved_total(factory)


# --- the happy path ---------------------------------------------------------------------


def test_every_approved_payout_is_paid_once_and_confirmed(
    factory: sessionmaker[Session], data: BatchData
) -> None:
    n = approve(factory)
    assert n == 175
    ledger = SimulatedLedger(factory)
    run = execute_batch(factory, ledger, data, RULES)
    assert run.stopped == "" and run.states == {"CONFIRMED": n}
    assert run.chain is not None and run.chain.ok
    assert count(factory, LedgerPayout) == n and ledger_total(factory) == approved_total(factory)
    for action in ("payout_intent", "payout_sent", "payout_confirmed"):
        assert len(actions(factory, action)) == n

    calls = ledger.calls
    again = execute_batch(factory, ledger, data, RULES)  # nothing left to do
    assert again.states == {"CONFIRMED": n} and ledger.calls == calls
    assert count(factory, LedgerPayout) == n


def test_only_what_a_person_approved_is_paid(
    factory: sessionmaker[Session], data: BatchData
) -> None:
    approve(factory, 3)
    run = execute_batch(factory, SimulatedLedger(factory), data, RULES)
    assert run.states == {"CONFIRMED": 3}
    assert count(factory, LedgerPayout) == 3


def test_the_write_ahead_record_comes_before_the_call(
    factory: sessionmaker[Session], data: BatchData
) -> None:
    approve(factory, 1)
    seen: list[str] = []

    class Watching(SimulatedLedger):
        def create(self, request: PayoutRequest) -> Result:
            with factory() as s:  # what is already committed when the call starts
                p = s.scalars(select(Payout)).one()
                seen.append(p.state)
                assert [e.action for e in s.scalars(select(AuditEvent))][-1] == "payout_intent"
            return super().create(request)

    execute_batch(factory, Watching(factory), data, RULES)
    assert seen == ["SUBMITTING"]


# --- bound B7: one key, one payout ------------------------------------------------------


def test_the_key_is_deterministic_and_fits_razorpayx() -> None:
    key = idempotency_key(1, "b1-i0001", "RELEASE_FULL", 118_000)
    assert key == idempotency_key(1, "b1-i0001", "RELEASE_FULL", 118_000)
    assert 4 <= len(key) <= 36 and key.isalnum()
    assert key != idempotency_key(1, "b1-i0001", "RELEASE_FULL", 117_999)
    assert key != idempotency_key(2, "b1-i0001", "RELEASE_FULL", 118_000)


def test_the_ledger_makes_one_payout_per_key(factory: sessionmaker[Session]) -> None:
    ledger = SimulatedLedger(factory)
    r = PayoutRequest("k" * 32, 1, "b1-i0001", "V01", 5_000)
    first, second = ledger.create(r), ledger.create(r)
    assert first == second and count(factory, LedgerPayout) == 1
    with pytest.raises(GatewayRejected, match="different request body"):
        ledger.create(dataclasses.replace(r, amount_paise=6_000))


def test_a_lost_reply_is_recovered_without_paying_twice(
    factory: sessionmaker[Session], data: BatchData
) -> None:
    n = approve(factory, 6)
    run = execute_batch(factory, SimulatedLedger(factory, Faults(lose_reply_on={2})), data, RULES)
    assert run.stopped.startswith("gateway unavailable")
    assert run.states == {"SENT": 1, "FAILED_RETRYABLE": 1, "PENDING": 4}
    assert count(factory, LedgerPayout) == 2  # the second payout was made; its reply was lost

    again = execute_batch(factory, SimulatedLedger(factory), data, RULES)
    assert again.states == {"CONFIRMED": n}
    assert count(factory, LedgerPayout) == n
    recovered = [e for e in actions(factory, "payout_sent") if e.outputs["found_on_retry"]]
    assert len(recovered) == 1
    no_double_payment(factory)


def test_an_outage_stops_the_run_and_the_rest_wait(
    factory: sessionmaker[Session], data: BatchData
) -> None:
    n = approve(factory, 6)
    run = execute_batch(factory, SimulatedLedger(factory, Faults(down_from=3)), data, RULES)
    assert run.states == {"SENT": 2, "FAILED_RETRYABLE": 1, "PENDING": 3}
    assert count(factory, LedgerPayout) == 2
    failed = actions(factory, "payout_failed")
    assert len(failed) == 1 and failed[0].outputs["retryable"] is True

    again = execute_batch(factory, SimulatedLedger(factory), data, RULES)
    assert again.states == {"CONFIRMED": n} and count(factory, LedgerPayout) == n
    no_double_payment(factory)


class Crash(BaseException):
    """The process dies: nothing after it runs, not even error handling."""


def test_a_crash_after_paying_is_found_by_its_key(
    factory: sessionmaker[Session], data: BatchData
) -> None:
    n = approve(factory, 3)

    class PaysThenDies(SimulatedLedger):
        def create(self, request: PayoutRequest) -> Result:
            super().create(request)
            raise Crash

    with pytest.raises(Crash):
        execute_batch(factory, PaysThenDies(factory), data, RULES)
    with factory() as s:
        assert [p.state for p in s.scalars(select(Payout))] == [
            "SUBMITTING",
            "APPROVED",
            "APPROVED",
        ]

    again = execute_batch(factory, SimulatedLedger(factory), data, RULES)
    assert again.states == {"CONFIRMED": n} and count(factory, LedgerPayout) == n
    no_double_payment(factory)


def test_a_crash_before_the_call_is_sent_once_on_resume(
    factory: sessionmaker[Session], data: BatchData
) -> None:
    approve(factory, 1)

    class DiesFirst(SimulatedLedger):
        def create(self, request: PayoutRequest) -> Result:
            raise Crash

    with pytest.raises(Crash):
        execute_batch(factory, DiesFirst(factory), data, RULES)
    assert count(factory, LedgerPayout) == 0
    again = execute_batch(factory, SimulatedLedger(factory), data, RULES)
    assert again.states == {"CONFIRMED": 1} and count(factory, LedgerPayout) == 1
    with factory() as s:
        assert s.scalars(select(Payout)).one().attempts == 2  # written ahead twice, paid once


# --- bound B6: kill switch ----------------------------------------------------------------


def test_nothing_is_sent_after_the_kill_switch(
    factory: sessionmaker[Session], data: BatchData
) -> None:
    approve(factory, 6)

    class KilledAfterTwo(SimulatedLedger):
        def create(self, request: PayoutRequest) -> Result:
            result = super().create(request)
            if self.calls == 2:
                write_atomically(
                    factory,
                    lambda s: queue.set_kill_switch(s, 1, set_by="Owner", reason="stop"),
                )
            return result

    run = execute_batch(factory, KilledAfterTwo(factory), data, RULES)
    assert run.stopped == "kill switch"
    assert run.states == {"SENT": 2, "PENDING": 4}
    assert count(factory, LedgerPayout) == 2

    ledger = SimulatedLedger(factory)
    again = execute_batch(factory, ledger, data, RULES)
    assert again.stopped == "kill switch" and count(factory, LedgerPayout) == 2
    assert ledger.calls == 0  # not even a look-up


# --- the bounds, re-checked right before paying -------------------------------------------


def test_a_payment_made_since_approval_refuses_the_payout_b1(
    factory: sessionmaker[Session], data: BatchData
) -> None:
    approve(factory, 2)
    with factory() as s:
        first = s.scalars(select(ApprovedInstruction).order_by(ApprovedInstruction.id)).first()
        assert first is not None
        invoice_id = first.invoice_id
    inv = next(i for i in data.register if i.invoice_id == invoice_id)
    paid = PriorPayout(
        payout_id="po-new",
        batch=1,
        vendor_id=inv.vendor_id,
        invoice_number=inv.invoice_number,
        amount_paise=inv.total_paise,
        paid_on=data.info.as_of,
    )
    changed = dataclasses.replace(data, prior_payouts=[*data.prior_payouts, paid])
    run = execute_batch(factory, SimulatedLedger(factory), changed, RULES)
    assert run.states == {"REFUSED": 1, "CONFIRMED": 1}
    (refused,) = actions(factory, "payout_refused")
    assert refused.inputs["invoice_id"] == invoice_id
    assert refused.outputs["reasons"][0].startswith("B1 ")
    assert count(factory, LedgerPayout) == 1


def test_a_hold_past_its_review_date_refuses_the_payout_b10(
    factory: sessionmaker[Session], data: BatchData
) -> None:
    approve(factory)
    with factory() as s:
        holds = s.scalar(
            select(func.count())
            .select_from(QueueItem)
            .where(QueueItem.state == "approved", QueueItem.action == "RELEASE_WITH_GST_HOLD")
        )
    late = data.info.as_of + timedelta(days=400)
    run = execute_batch(factory, SimulatedLedger(factory), data, RULES, as_of=late)
    assert holds and run.states["REFUSED"] == holds
    reasons = [e.outputs["reasons"][0] for e in actions(factory, "payout_refused")]
    assert all(r.startswith("B10 ") for r in reasons)


def test_a_decision_changed_after_approval_is_not_paid(
    factory: sessionmaker[Session], data: BatchData
) -> None:
    approve(factory, 1)
    with factory() as s:
        item = s.scalars(select(QueueItem).where(QueueItem.state == "approved")).one()
        item.document = dict(item.document, release_paise=item.document["release_paise"] + 1)
        s.commit()
    run = execute_batch(factory, SimulatedLedger(factory), data, RULES)
    assert run.states == {"REFUSED": 1} and count(factory, LedgerPayout) == 0


# --- what the gateway says back -------------------------------------------------------------


def test_a_wrong_amount_from_the_gateway_is_never_recorded_as_paid(
    factory: sessionmaker[Session], data: BatchData
) -> None:
    approve(factory, 1)

    class Overpays(SimulatedLedger):
        def create(self, request: PayoutRequest) -> Result:
            r = super().create(request)
            return dataclasses.replace(r, amount_paise=r.amount_paise + 1)

    run = execute_batch(factory, Overpays(factory), data, RULES)
    assert run.states == {"NEEDS_REVIEW": 1}  # money moved, so never "FAILED"
    assert "expected" in actions(factory, "payout_needs_review")[0].outputs["reason"]


def test_a_rejected_request_fails_without_stopping_the_batch(
    factory: sessionmaker[Session], data: BatchData
) -> None:
    approve(factory, 3)

    class RefusesFirst(SimulatedLedger):
        def create(self, request: PayoutRequest) -> Result:
            if self.calls == 0:
                self.calls += 1
                raise GatewayRejected("account closed")
            return super().create(request)

    run = execute_batch(factory, RefusesFirst(factory), data, RULES)
    assert run.states == {"FAILED": 1, "CONFIRMED": 2}


def test_unfinished_payouts_are_confirmed_later(
    factory: sessionmaker[Session], data: BatchData
) -> None:
    approve(factory, 2)
    ledger = SimulatedLedger(factory, status="processing")
    assert execute_batch(factory, ledger, data, RULES).states == {"SENT": 2}
    ledger.settle()
    assert execute_batch(factory, ledger, data, RULES).states == {"CONFIRMED": 2}


@pytest.mark.parametrize(("ended", "state"), [("failed", "FAILED"), ("reversed", "REVERSED")])
def test_a_payout_that_ends_unpaid_is_recorded_and_not_resent(
    factory: sessionmaker[Session], data: BatchData, ended: str, state: str
) -> None:
    approve(factory, 1)
    ledger = SimulatedLedger(factory, status="processing")
    execute_batch(factory, ledger, data, RULES)
    ledger.settle(ended)
    run = execute_batch(factory, ledger, data, RULES)
    assert run.states == {state: 1}
    assert count(factory, LedgerPayout) == 1  # not paid again: a person decides what next


# --- RazorpayX test mode, against a mock transport -------------------------------------------

PAYOUTS = CFG.payouts.model_copy(update={"fund_accounts": {"V01": "fa_test_V01"}})
REQ = PayoutRequest("a" * 32, 1, "b1-i0001", "V01", 118_000)


def gateway(handler: object) -> RazorpayXGateway:
    client = httpx.Client(
        base_url="https://api.razorpay.com",
        transport=httpx.MockTransport(handler),  # type: ignore[arg-type]
    )
    return RazorpayXGateway(client, "2323230000000000", PAYOUTS)


def test_razorpayx_create_sends_the_key_and_the_exact_amount() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = json.loads(request.content)
        return httpx.Response(
            200, json={"id": "pout_1", "status": "processing", "amount": body["amount"]}
        )

    result = gateway(handler).create(REQ)
    assert result == Result("pout_1", "processing", 118_000)
    (req,) = seen
    assert req.method == "POST" and req.url.path == "/v1/payouts"
    assert req.headers["X-Payout-Idempotency"] == REQ.idempotency_key
    body = json.loads(req.content)
    assert body["amount"] == 118_000 and body["currency"] == "INR"
    assert body["fund_account_id"] == "fa_test_V01"
    assert body["reference_id"] == REQ.idempotency_key  # so get() can find it
    assert body["queue_if_low_balance"] is False


def test_razorpayx_get_looks_the_key_up_by_reference_id() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["reference_id"] == REQ.idempotency_key
        assert request.url.params["account_number"] == "2323230000000000"
        ours = {"id": "pout_1", "status": "processed", "amount": 118_000}
        items = [
            {**ours, "id": "pout_0", "reference_id": "someone-else"},
            {**ours, "reference_id": REQ.idempotency_key},
        ]
        return httpx.Response(200, json={"entity": "collection", "count": 1, "items": items})

    assert gateway(handler).get(REQ.idempotency_key) == Result("pout_1", "processed", 118_000)

    def empty(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"entity": "collection", "count": 0, "items": []})

    assert gateway(empty).get(REQ.idempotency_key) is None


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (httpx.Response(500), GatewayUnavailable),
        (httpx.Response(429), GatewayUnavailable),
        (
            httpx.Response(400, json={"error": {"description": "Invalid fund account"}}),
            GatewayRejected,
        ),
    ],
    ids=["server-error", "rate-limited", "bad-request"],
)
def test_razorpayx_errors_say_whether_to_retry(response: httpx.Response, error: type) -> None:
    with pytest.raises(error):
        gateway(lambda request: response).create(REQ)


def test_razorpayx_a_lost_connection_may_have_paid() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("no reply", request=request)

    with pytest.raises(GatewayUnavailable):
        gateway(handler).create(REQ)


def test_razorpayx_needs_a_fund_account_for_the_vendor() -> None:
    def never(request: httpx.Request) -> httpx.Response:
        raise AssertionError("must not be called")

    with pytest.raises(GatewayRejected, match="no RazorpayX test fund account"):
        gateway(never).create(dataclasses.replace(REQ, vendor_id="V99"))


@pytest.mark.parametrize(
    ("env", "why"),
    [
        ({}, "not set"),
        (
            {
                "razorpayx_key_id": "rzp_live_abc",
                "razorpayx_key_secret": "s",
                "razorpayx_account_number": "1",
            },
            "TEST keys",
        ),
    ],
    ids=["missing", "live-key"],
)
def test_razorpayx_refuses_missing_or_live_keys(env: dict[str, str], why: str) -> None:
    settings = EnvSettings(_env_file=None, **env)
    with pytest.raises(NotConfigured, match=why):
        RazorpayXGateway.from_env(PAYOUTS, settings)


def test_razorpayx_accepts_test_keys() -> None:
    settings = EnvSettings(
        _env_file=None,
        razorpayx_key_id="rzp_test_abc",
        razorpayx_key_secret="s",
        razorpayx_account_number="1",
    )
    assert RazorpayXGateway.from_env(PAYOUTS, settings).name == "razorpayx-test"


def test_a_failed_look_up_on_resume_sends_nothing(
    factory: sessionmaker[Session], data: BatchData
) -> None:
    approve(factory, 3)
    execute_batch(factory, SimulatedLedger(factory, Faults(lose_reply_on={1})), data, RULES)
    assert count(factory, LedgerPayout) == 1
    down = SimulatedLedger(factory, Faults(down_from=1))
    run = execute_batch(factory, down, data, RULES)  # can't tell whether it went out
    assert run.stopped.startswith("gateway unavailable")
    assert run.states == {"FAILED_RETRYABLE": 1, "PENDING": 2}
    assert count(factory, LedgerPayout) == 1  # so nothing was sent again


def test_a_failed_look_up_while_confirming_leaves_it_sent(
    factory: sessionmaker[Session], data: BatchData
) -> None:
    approve(factory, 2)
    execute_batch(factory, SimulatedLedger(factory, status="processing"), data, RULES)
    run = execute_batch(factory, SimulatedLedger(factory, Faults(down_from=1)), data, RULES)
    assert run.stopped.startswith("gateway unavailable while confirming")
    assert run.states == {"SENT": 2} and count(factory, LedgerPayout) == 2
