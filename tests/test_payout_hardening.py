"""Payout failures found in the 22 Dec 2026 review: each test failed before its fix.

The question behind all of them: when the gateway's answer is wrong, odd or
changes later, do our books still say where the money is?
"""

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from test_payouts import (
    REQ,
    RULES,
    actions,
    approve,
    count,
    data,  # noqa: F401  (fixtures)
    dataset,  # noqa: F401
    factory,  # noqa: F401
    gateway,
    no_double_payment,
)

from invoiceguard.data_gen.files import BatchData
from invoiceguard.db.models import LedgerPayout, Payout, QueueItem
from invoiceguard.payouts.executor import execute_batch
from invoiceguard.payouts.gateway import (
    GatewayMisconfigured,
    GatewayRejected,
    GatewayUnavailable,
    PayoutRequest,
    Result,
)
from invoiceguard.payouts.ledger import Faults, SimulatedLedger

Factory = sessionmaker[Session]


def states(f: Factory) -> list[str]:
    with f() as s:
        return list(s.scalars(select(Payout.state).order_by(Payout.id)))


def test_wrong_keys_stop_the_run_and_fail_no_payout(factory: Factory, data: BatchData) -> None:  # noqa: F811
    """A 401 is about us, not the payout: marking all of them FAILED would strand them."""
    approve(factory, 3)

    class BadKeys(SimulatedLedger):
        def create(self, request: PayoutRequest) -> Result:
            raise GatewayMisconfigured("RazorpayX refused our keys (401)")

    run = execute_batch(factory, BadKeys(factory), data, RULES)
    assert "401" in run.stopped
    assert states(factory) == ["FAILED_RETRYABLE", "PENDING", "PENDING"]
    fixed = execute_batch(factory, SimulatedLedger(factory), data, RULES)  # keys corrected
    assert fixed.states == {"CONFIRMED": 3}
    no_double_payment(factory)


@pytest.mark.parametrize("status", [401, 403])
def test_razorpayx_auth_errors_are_not_payout_failures(status: int) -> None:
    with pytest.raises(GatewayMisconfigured):
        gateway(lambda _: httpx.Response(status, json={"error": {}})).create(REQ)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, content=b"<html>proxy page</html>"),
        httpx.Response(200, json={"id": "pout_1"}),
        httpx.Response(200, json=["not", "an", "object"]),
    ],
)
def test_an_unreadable_success_may_have_paid(response: httpx.Response) -> None:
    """A 200 we can't read is not a refusal: the payout may exist, so look it up later."""
    with pytest.raises(GatewayUnavailable):
        gateway(lambda _: response).create(REQ)


def test_a_wrong_amount_still_counts_as_money_out(factory: Factory, data: BatchData) -> None:  # noqa: F811
    """Money moved, just not the amount we asked for: never FAILED, which reads as 'not paid'."""
    approve(factory, 2)

    class WrongAmount(SimulatedLedger):
        def create(self, request: PayoutRequest) -> Result:
            r = super().create(request)
            return Result(r.gateway_ref, r.status, r.amount_paise - 1)

    execute_batch(factory, WrongAmount(factory), data, RULES)
    assert states(factory) == ["NEEDS_REVIEW", "NEEDS_REVIEW"]
    with factory() as s:
        assert all(p.gateway_ref for p in s.scalars(select(Payout)))  # traceable at the bank


def test_a_wrong_amount_found_on_resume_does_not_crash_the_run(
    factory: Factory,  # noqa: F811
    data: BatchData,  # noqa: F811
) -> None:
    approve(factory, 2)
    execute_batch(
        factory, SimulatedLedger(factory, Faults(lose_reply_on=frozenset({1}))), data, RULES
    )

    class WrongAmount(SimulatedLedger):
        def get(self, idempotency_key: str) -> Result | None:
            r = super().get(idempotency_key)
            return Result(r.gateway_ref, r.status, r.amount_paise + 1) if r else None

    run = execute_batch(factory, WrongAmount(factory), data, RULES)
    assert run.stopped == ""
    assert states(factory)[0] == "NEEDS_REVIEW"
    no_double_payment(factory)


@pytest.mark.parametrize("error", [GatewayRejected, GatewayMisconfigured])
def test_a_refused_look_up_stops_the_run_cleanly(
    factory: Factory,  # noqa: F811
    data: BatchData,  # noqa: F811
    error: type[Exception],
) -> None:
    """A refused look-up says nothing about the payout, so nothing may be sent or failed."""
    approve(factory, 2)
    execute_batch(
        factory, SimulatedLedger(factory, Faults(lose_reply_on=frozenset({1}))), data, RULES
    )

    class NoLookUp(SimulatedLedger):
        def get(self, idempotency_key: str) -> Result | None:
            raise error("look-up refused")

    run = execute_batch(factory, NoLookUp(factory), data, RULES)
    assert "look-up refused" in run.stopped
    assert states(factory) == ["FAILED_RETRYABLE", "PENDING"]
    assert count(factory, LedgerPayout) == 1


def test_a_second_executor_never_reopens_a_finished_payout(
    factory: Factory,  # noqa: F811
    data: BatchData,  # noqa: F811
) -> None:
    """Two `pay` commands at once: the slower one must not move SENT back to SUBMITTING."""
    approve(factory, 1)

    class Racing(SimulatedLedger):
        raced = False

        def get(self, idempotency_key: str) -> Result | None:
            found = super().get(idempotency_key)
            if not Racing.raced:  # the other process finishes just after our look-up
                Racing.raced = True
                execute_batch(factory, SimulatedLedger(factory), data, RULES)
                return None
            return found

    execute_batch(factory, SimulatedLedger(factory, Faults(down_from=1)), data, RULES)
    execute_batch(factory, Racing(factory), data, RULES)
    assert states(factory) == ["CONFIRMED"]
    assert len(actions(factory, "payout_sent")) == 1
    no_double_payment(factory)


@pytest.mark.parametrize("first", [None, "Second", " second "])
def test_b11_the_executor_refuses_a_large_payment_one_person_approved(
    factory: Factory,  # noqa: F811
    data: BatchData,  # noqa: F811
    first: str | None,
) -> None:
    """Even if the approval step let one through: the last check stands on its own."""
    limit = RULES.second_approval_above
    approve(factory, above=limit)
    with factory() as s:
        big = list(s.scalars(select(QueueItem).where(QueueItem.release_paise > limit)))
        assert len(big) > 1
        broken = big[0].invoice_id
        big[0].first_approver = first
        s.commit()
    run = execute_batch(factory, SimulatedLedger(factory), data, RULES)
    assert run.states["REFUSED"] == 1
    with factory() as s:
        refused = s.scalars(select(Payout).filter_by(state="REFUSED")).one()
        assert refused.invoice_id == broken and (refused.last_error or "").startswith("B11")
        assert s.scalar(select(LedgerPayout).filter_by(invoice_id=broken)) is None
