# Payouts (Phase 9)

> Demo, not tax advice. Synthetic data only. The simulated ledger moves no
> real money; the RazorpayX gateway accepts TEST keys only.

The executor pays what a person approved, once each, and can be stopped,
crashed or cut off at any point without paying twice.

Code: [`payouts/executor.py`](../src/invoiceguard/payouts/executor.py),
[`payouts/gateway.py`](../src/invoiceguard/payouts/gateway.py) (the interface),
[`payouts/ledger.py`](../src/invoiceguard/payouts/ledger.py) (simulated),
[`payouts/razorpayx.py`](../src/invoiceguard/payouts/razorpayx.py) (RazorpayX test mode).

Run: `uv run invoiceguard pay --batch 1` (simulated) or
`--gateway razorpayx-test` (needs test keys in `.env`).

## One gateway interface, two gateways

`create(request) -> Result` and `get(idempotency_key) -> Result | None`.

- **`SimulatedLedger`**: a table with a unique idempotency key. It commits on
  its own, apart from the executor, like a real bank would. It follows the
  same rule as RazorpayX: the same key returns the payout already made; the
  same key with a different body is refused. A fault injector makes it go
  down from call *k*, or pay and then lose the reply.
- **`RazorpayXGateway`**: `POST /v1/payouts` with the `X-Payout-Idempotency`
  header, HTTP Basic auth with test keys, amount in paise, `queue_if_low_balance`
  false. Each vendor needs a test fund account (`settings.yaml`, `payouts.fund_accounts`).
  It refuses any key id that does not start with `rzp_test_`.
  **Not yet tried against the real API:** there are no test keys yet. It is
  tested against a mock transport built from Razorpay's docs (read 19 Dec 2026).

Errors come in three kinds, and the difference matters:

| Kind | Meaning | Executor does |
|---|---|---|
| `GatewayUnavailable` | No usable answer: timeout, connection lost, 5xx, 408, 409, 429, or a 200 we can't read. **The payout may have been made.** | Marks it FAILED_RETRYABLE, parks the rest as PENDING, stops |
| `GatewayMisconfigured` | The gateway refused *us* (401, 403), not this payout. | Marks it FAILED_RETRYABLE, stops the run. Fix the keys and run again |
| `GatewayRejected` | The gateway refused it (4xx, no fund account). Nothing was paid. | Marks it FAILED, carries on with the next |

## The idempotency key (bound B7)

`sha256(batch | invoice_id | action | amount_paise)`, cut to its first 32 hex
characters (128 bits). The same payout always gets the same key, so a retry
after a crash reuses it and can never create a second payout.

**Two corrections to the plan, from Razorpay's docs:**

- RazorpayX accepts keys of 4–36 characters, so the plan's full 64-character
  hash would be refused. 32 characters fit.
- There is no look-up by key. The key is also sent as `reference_id` (up to 40
  characters), and `GET /v1/payouts?reference_id=...` finds the payout.

Razorpay warns never to retry with a *new* key while the first payout may still
be processing: both would be paid. The executor never changes a key. A payout
that ends `failed` is marked FAILED, one that ends `reversed` is marked REVERSED,
and both are left for a person.

## What happens to each approved payout

```
APPROVED ──► SUBMITTING ──► SENT ──► CONFIRMED ──► REVERSED
   │             │            ├────► REVERSED      (the bank returned the money)
   │             │            └────► FAILED        (ended failed / cancelled / rejected)
   │             ├─► FAILED_RETRYABLE  (no answer: may have gone out)
   │             └─► FAILED            (gateway refused it)
   ├─► REFUSED                         (a bound failed right before paying)
   └─► PENDING                         (the run stopped before reaching it)

NEEDS_REVIEW: money may have moved in a way nobody expected (a different amount,
or a payment for something we thought was refused). Counts as money out (B1).
```

For each payout, in order:

1. **Re-check right before paying:**
   - the batch's kill switch (B6);
   - that the review document still matches the hash the person approved, and
     the amount is the approved amount;
   - that a release above ₹5 lakh has two different approvers (B11);
   - every money bound (B1–B4, B9, B10), re-derived from the invoices, the
     prior payouts and what this executor already sent.

   A failed bound refuses that one payout (`payout_refused` event, with the reason).
2. **Write ahead.** SUBMITTING and a `payout_intent` event are committed
   *before* the gateway is called. After a crash, the executor knows exactly
   which calls may have gone out.
3. **Call the gateway.** On success: SENT and `payout_sent`. If the gateway's
   answer has a different amount, it goes to a person (NEEDS_REVIEW).
4. **Resume.** On the next run, anything SUBMITTING or FAILED_RETRYABLE is first
   looked up by its key. If the gateway has it, it is recorded as SENT
   (`found_on_retry: true`) and **not sent again**. If it doesn't, it is sent
   with the same key. If the look-up itself fails, nothing is sent and the run stops.
5. **Confirm.** SENT payouts are looked up: `processed` becomes CONFIRMED,
   `reversed` becomes REVERSED, and `failed`, `cancelled` or `rejected` becomes FAILED.

## Webhooks (added 22 Dec 2026)

`POST /webhooks/razorpayx` takes RazorpayX's status updates
([`payouts/webhook.py`](../src/invoiceguard/payouts/webhook.py)). Polling alone
misses one case: RazorpayX can report a payout `processed` and later `reversed`.

- **Signed.** The HMAC-SHA256 of the raw body must match `X-Razorpay-Signature`.
  A wrong signature gets 401 and nothing is recorded. With no secret set, every
  webhook gets 503, so Razorpay keeps retrying.
- **Repeated or out of order.** Razorpay promises neither once-only nor ordered
  delivery. Each event id is applied once. That header is not covered by the
  signature, so the state rules must also be safe to repeat, and they are. A
  property test shuffles and repeats the events: with a reversal among them, the
  payout always ends REVERSED.
- **One set of rules.** Webhooks and polling both go through `states.apply_result`.
- **No power.** A webhook can't approve or send anything (bound B8's test sends a
  correctly signed one).
- The body is not stored, because real ones carry bank details.

To use it, set `RAZORPAYX_WEBHOOK_SECRET` in `.env`. Not yet tried with real
Razorpay webhooks; that needs a test account and a public URL.

## Bugs found in review (22 Dec 2026)

Reviewed as if by a payments engineer. Each has a test in
`tests/test_payout_hardening.py`, written first and failing before the fix.

| Bug | What would have happened |
|---|---|
| Wrong API keys (401) were treated as "this payout was refused" | One bad key marks every approved payout permanently FAILED |
| A payment of a different amount was marked FAILED | The books say "not paid" while money has left, and B1 stops counting it |
| The same thing found on resume raised an error nobody caught | The run crashes |
| A look-up refused with a 4xx was not caught | The run crashes |
| A 200 with unreadable JSON was not caught | The run crashes, though a resume would have recovered |
| Two `pay` commands at once could reopen a finished payout | The payout is recorded as sent twice. The key still stopped a second payment |

The earlier 100-crash demo passed with all six present: it injected outages,
crashes and lost replies, but never a *wrong* answer.

## Measured

- **Batch 1, rules only, by hand** (scratch database):
  - Setup: all 175 pending payouts approved, then the reply to payout 50 "lost".
  - Run 1 stopped: 49 sent, 1 retryable, 125 pending.
  - Run 2 found payout 50 by its key, then paid the rest: **175 confirmed, 175
    ledger payouts, ₹1,11,98,514.51 paid = exactly the approved total.**
  - Audit chain verified: 1,103 events.
- Tests:
  - every approved payout paid once;
  - only approved ones paid;
  - the write-ahead record is committed before the call;
  - the key is deterministic and fits RazorpayX;
  - one key gives one payout;
  - lost reply, outage, crash after paying and crash before the call: each
    resumes with no double payment;
  - the kill switch stops everything after it, even look-ups;
  - B1 (a payment made since approval) and B10 (a hold past its review date)
    refuse at pay time;
  - a document changed after approval is not paid;
  - a wrong amount from the gateway goes to a person;
  - a rejected request doesn't stop the batch;
  - late confirmation; a payout that ends reversed;
  - RazorpayX request shape, look-up, error kinds, missing fund account, live keys refused.

## The failure demo (Phase 10)

`uv run invoiceguard demo-failure` approves 20 payouts of batch 1 through the
approval route, in throwaway databases, then:

1. **Outage:** the API is down from call 6. The run stops with 5 sent, 1
   retryable and 14 pending; the audit log's last events show the intent and the
   failure for the invoice where it stopped. The next run confirms all 20.
2. **Lost reply:** payout 4 is made but its reply is lost. The next run looks
   its key up, finds the payout (`found_on_retry`), and the ledger has exactly
   one payout for that invoice. All 20 confirmed.
3. **Kill switch:** pressed after payout 5. 5 sent, 15 pending; a later run makes
   no gateway call at all.

Then **100 seeded runs** each fail one to three times at a random gateway call
(API down, lost reply, crash just before a call, crash just after a payout, kill
switch) before running clean. 131 failures fired (26 down, 28 lost reply, 32
crash before call, 21 crash after pay, 24 kill). **0 invoices paid twice, 0
payouts above their approved amount, and the audit chain verified after every
attempt of every run.** 76 runs ended with all 20 payouts confirmed; the other
24 were stopped by the kill switch, with nothing paid after it. Full table:
[eval/failure_demo.md](../eval/failure_demo.md), written by the command.

## Limits

- **RazorpayX untried live.** It needs the Owner's test keys, the test account
  number and a test fund account per vendor.
- **Past payouts are read from the batch files and this executor's own
  records, not from the Razorpay MCP server.** The MCP reader (PLAN.md, 4.9) is
  not built: it needs test keys too. The interface would be the same.
- The kill switch is checked inside the write-ahead transaction. A switch set
  in the moment between that commit and the gateway call doesn't stop that one
  call; it stops every call after it.
- **A missed reversal.** Confirmed payouts are not polled again, so a reversal is
  seen only through its webhook. If webhooks are off for longer than Razorpay's
  24 hours of retries, it is missed until someone checks.
- **REVERSED, FAILED and NEEDS_REVIEW have no follow-up route.** A person sees
  them but can't yet approve a fresh payout for the same invoice in the same batch.
