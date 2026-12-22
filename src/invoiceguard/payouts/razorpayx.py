"""RazorpayX Payouts in TEST mode, behind the same interface as the simulated ledger.

API facts used (razorpay.com/docs/api/x, read 19 Dec 2026):
- POST /v1/payouts with HTTP Basic auth (key id, key secret); amount in paise;
  the `X-Payout-Idempotency` header is mandatory, 4-36 characters. A repeat
  with the same key returns the saved payout; a different body is refused.
- There is no look-up by idempotency key, so `reference_id` (up to 40
  characters) is set to the key, and GET /v1/payouts?reference_id=... finds it.
- Final statuses: processed; failed, cancelled, rejected; reversed (which can
  also follow processed).
- 401 is an authentication error (razorpay.com/docs/errors/x, read 22 Dec 2026).

Refuses live keys: only a key id starting `rzp_test_` is accepted. Not yet
tried against the real API (no test keys yet); tested with a mock transport.
"""

from collections.abc import Mapping
from typing import Any

import httpx

from invoiceguard.payouts.gateway import (
    GatewayMisconfigured,
    GatewayRejected,
    GatewayUnavailable,
    PayoutRequest,
    Result,
)
from invoiceguard.settings import EnvSettings, PayoutSettings

BASE_URL = "https://api.razorpay.com"
TEST_KEY_PREFIX = "rzp_test_"
TIMEOUT_SECONDS = 20.0
NO_USABLE_ANSWER = frozenset({408, 409, 429})  # timeout, conflict, rate limit: try again later
OUR_FAULT = frozenset({401, 403})  # keys or permissions, not this payout


class NotConfigured(RuntimeError):
    """Test keys, the test account number or a vendor's fund account are missing."""


class RazorpayXGateway:
    name = "razorpayx-test"

    def __init__(
        self,
        client: httpx.Client,
        account_number: str,
        settings: PayoutSettings,
    ) -> None:
        self._client = client
        self._account = account_number
        self._settings = settings

    @classmethod
    def from_env(
        cls, settings: PayoutSettings, env: EnvSettings | None = None
    ) -> "RazorpayXGateway":
        env = env or EnvSettings()
        key_id = env.razorpayx_key_id.get_secret_value() if env.razorpayx_key_id else ""
        secret = env.razorpayx_key_secret.get_secret_value() if env.razorpayx_key_secret else ""
        account = env.razorpayx_account_number or ""
        if not (key_id and secret and account):
            raise NotConfigured("RazorpayX test keys and account number are not set in .env")
        if not key_id.startswith(TEST_KEY_PREFIX):
            raise NotConfigured("only RazorpayX TEST keys (rzp_test_...) are accepted")
        client = httpx.Client(
            base_url=BASE_URL,
            auth=(key_id, secret),
            timeout=TIMEOUT_SECONDS,
        )
        return cls(client, account, settings)

    def _body(self, r: PayoutRequest) -> dict[str, Any]:
        fund_account = self._settings.fund_accounts.get(r.vendor_id)
        if not fund_account:
            raise GatewayRejected(f"no RazorpayX test fund account for vendor {r.vendor_id}")
        return {
            "account_number": self._account,
            "fund_account_id": fund_account,
            "amount": r.amount_paise,
            "currency": "INR",
            "mode": self._settings.razorpayx_mode,
            "purpose": self._settings.razorpayx_purpose,
            "queue_if_low_balance": False,
            "reference_id": r.idempotency_key,
            "narration": self._settings.razorpayx_narration,
            "notes": {"batch": str(r.batch), "invoice_id": r.invoice_id},
        }

    def _send(self, method: str, url: str, **kwargs: Any) -> Mapping[str, Any]:
        try:
            response = self._client.request(method, url, **kwargs)
        except httpx.TransportError as err:  # timeouts, refused connections, lost replies
            raise GatewayUnavailable(f"{type(err).__name__}: {err}") from err
        if response.status_code >= 500 or response.status_code in NO_USABLE_ANSWER:
            raise GatewayUnavailable(f"RazorpayX answered {response.status_code}")
        if response.status_code in OUR_FAULT:
            raise GatewayMisconfigured(
                f"RazorpayX refused our keys ({response.status_code}): {_reason(response)}"
            )
        if response.status_code >= 400:
            raise GatewayRejected(
                f"RazorpayX refused ({response.status_code}): {_reason(response)}"
            )
        try:
            body = response.json()
        except ValueError as err:
            raise GatewayUnavailable("RazorpayX answered 200 with unreadable JSON") from err
        if not isinstance(body, dict):
            raise GatewayUnavailable("RazorpayX answered 200 with an unexpected body")
        return body

    def create(self, request: PayoutRequest) -> Result:
        body = self._body(request)
        payout = self._send(
            "POST",
            "/v1/payouts",
            json=body,
            headers={"X-Payout-Idempotency": request.idempotency_key},
        )
        return _result(payout)

    def get(self, idempotency_key: str) -> Result | None:
        found = self._send(
            "GET",
            "/v1/payouts",
            params={"account_number": self._account, "reference_id": idempotency_key},
        )
        # Check the reference ourselves: if the filter were ever ignored, the first
        # item would be somebody else's payout.
        items = found.get("items") or []
        mine = [i for i in items if i.get("reference_id") == idempotency_key]
        return _result(mine[0]) if mine else None


def _result(payout: Mapping[str, Any]) -> Result:
    """The payout, or GatewayUnavailable: a 200 we can't read may still have paid."""
    try:
        return Result(
            gateway_ref=str(payout["id"]),
            status=str(payout["status"]),
            amount_paise=int(payout["amount"]),
        )
    except (KeyError, TypeError, ValueError) as err:
        raise GatewayUnavailable("RazorpayX's answer has no id, status or amount") from err


def _reason(response: httpx.Response) -> str:
    """The API's own error description, never the request (it carries account details)."""
    try:
        error = response.json().get("error", {})
        return str(error.get("description") or error.get("code") or "no reason given")
    except ValueError:
        return "no reason given"
