"""The payout gateway interface (PLAN.md, 4.9).

Two implementations sit behind it: `SimulatedLedger` (always available) and
`RazorpayXGateway` (RazorpayX test mode, when test keys exist). The executor
only ever talks to this interface.

The idempotency key is derived from the payout itself, so a retry after a
crash produces the same key and the gateway returns the payout it already
made instead of making a second one (bound B7).
"""

import hashlib
from dataclasses import dataclass
from typing import Protocol

KEY_LENGTH = 32  # RazorpayX accepts 4-36 characters; 32 hex characters = 128 bits
FINAL_OK = "processed"
REVERSED_STATUS = "reversed"  # the money came back, possibly after "processed"
FINAL_FAILED = frozenset({"failed", "cancelled", "rejected"})


def idempotency_key(batch: int, invoice_id: str, action: str, amount_paise: int) -> str:
    """sha256(batch | invoice_id | action | amount_paise), cut to RazorpayX's limit."""
    text = f"{batch}|{invoice_id}|{action}|{amount_paise}"
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:KEY_LENGTH]


@dataclass(frozen=True)
class PayoutRequest:
    idempotency_key: str
    batch: int
    invoice_id: str
    vendor_id: str
    amount_paise: int


@dataclass(frozen=True)
class Result:
    gateway_ref: str  # the gateway's payout id (pout_... at RazorpayX)
    status: str  # the gateway's own status word, e.g. processing, processed, failed
    amount_paise: int


class GatewayUnavailable(Exception):
    """No usable answer: the payout may or may not have been made. Retry with the same key."""


class GatewayRejected(Exception):
    """The gateway refused the request; no payout was made for it."""


class GatewayMisconfigured(Exception):
    """The gateway refused *us* (wrong keys, no permission), not this payout. Stop the run."""


class PayoutGateway(Protocol):
    name: str

    def create(self, request: PayoutRequest) -> Result: ...

    def get(self, idempotency_key: str) -> Result | None: ...
