"""A simulated payout system with the same idempotency rules as RazorpayX.

It stands in for the bank side: it commits on its own, apart from the
executor's transactions, so a crash between "the ledger paid" and "the
executor recorded it" is possible, exactly as with a real gateway.

- One idempotency key gives at most one payout. A repeat with the same body
  returns the saved payout; a repeat with a different body is refused.
- `Faults` makes it fail on purpose: down from call k onward, or pay and then
  lose the reply on chosen calls (the case idempotency keys exist for).
"""

import hashlib
import json
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from invoiceguard.db.models import LedgerPayout
from invoiceguard.payouts.gateway import (
    GatewayRejected,
    GatewayUnavailable,
    PayoutRequest,
    Result,
)


@dataclass
class Faults:
    down_from: int | None = None  # calls numbered from 1; this call and every later one fail
    lose_reply_on: Collection[int] = field(default_factory=frozenset)  # paid, reply lost


def _body_hash(r: PayoutRequest) -> str:
    body = [r.batch, r.invoice_id, r.vendor_id, r.amount_paise]
    return hashlib.sha256(json.dumps(body).encode("utf-8")).hexdigest()


def _result(row: LedgerPayout) -> Result:
    return Result(gateway_ref=row.gateway_ref, status=row.status, amount_paise=row.amount_paise)


class SimulatedLedger:
    name = "simulated"

    def __init__(
        self,
        factory: sessionmaker[Session],
        faults: Faults | None = None,
        status: str = "processed",
    ) -> None:
        self._factory = factory
        self.faults = faults or Faults()
        self._status = status  # status a new payout gets; "processing" leaves it unconfirmed
        self.calls = 0  # every create and get, for the fault schedule and the tests

    def _call(self) -> int:
        self.calls += 1
        down = self.faults.down_from
        if down is not None and self.calls >= down:
            raise GatewayUnavailable(f"simulated outage (call {self.calls})")
        return self.calls

    def create(self, request: PayoutRequest) -> Result:
        call = self._call()
        with self._factory() as s:
            row = s.scalars(
                select(LedgerPayout).filter_by(idempotency_key=request.idempotency_key)
            ).first()
            if row is not None:
                if row.body_hash != _body_hash(request):
                    raise GatewayRejected("same idempotency key with a different request body")
                result = _result(row)
            else:
                n = (s.scalar(select(func.count()).select_from(LedgerPayout)) or 0) + 1
                row = LedgerPayout(
                    idempotency_key=request.idempotency_key,
                    gateway_ref=f"sim_pout_{n:06d}",
                    batch=request.batch,
                    invoice_id=request.invoice_id,
                    vendor_id=request.vendor_id,
                    amount_paise=request.amount_paise,
                    status=self._status,
                    body_hash=_body_hash(request),
                    created_at=datetime.now(UTC).isoformat(),
                )
                s.add(row)
                s.commit()
                result = _result(row)
        if call in self.faults.lose_reply_on:
            raise GatewayUnavailable(f"simulated lost reply (call {call}); the payout was made")
        return result

    def get(self, idempotency_key: str) -> Result | None:
        self._call()
        with self._factory() as s:
            row = s.scalars(select(LedgerPayout).filter_by(idempotency_key=idempotency_key)).first()
            return _result(row) if row is not None else None

    def settle(self, status: str = "processed") -> int:
        """Move every unfinished payout to `status` (the bank finishing its work)."""
        with self._factory() as s:
            rows = list(s.scalars(select(LedgerPayout).filter_by(status="processing")))
            for row in rows:
                row.status = status
            s.commit()
            return len(rows)
