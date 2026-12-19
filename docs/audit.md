# Audit log (Phase 7)

> Demo, not tax advice. Synthetic data only.

Every step that touches an invoice's money is written to one append-only,
hash-chained log, so anyone can later rebuild *why* money moved and check that
nobody changed the record afterwards.

Code: [`db/audit.py`](../src/invoiceguard/db/audit.py) (the chain),
[`db/events.py`](../src/invoiceguard/db/events.py) (the event types),
[`pipeline.py`](../src/invoiceguard/pipeline.py) (one batch end to end).

## The chain

- Each row stores the hash of the row before it. Changing or removing any row
  breaks every hash after it, and `verify_chain` names the first bad row.
- SQLite triggers refuse `UPDATE` and `DELETE` on `audit_log`. The chain
  catches edits that get around the triggers (for example, editing the file).
- `prev_hash` is `UNIQUE`: two rows can't follow the same row, so the chain
  can't fork into two branches.

## Event types

Each type has a fixed actor and a checked schema (pydantic, unknown fields
refused). A bad event (negative money, a typo'd field, a missing field) fails
when it is written and nothing is saved.

| Event | Actor | Records | Written from |
|---|---|---|---|
| `batch_started` | system | arm, as-of date, invoice count | Phase 7 |
| `matched` | system | matcher status, reason codes, matched and candidate rows | Phase 7 |
| `resolver_proposed` | agent | model, prompt hash, cost, tokens, tool calls, the raw structured reply, why it was rejected (if it was) | Phase 7 |
| `verified` | system | passed or not, the final status, every check with its detail | Phase 7 |
| `decided` | system | status, action, held and released paise, legal basis, bounds that changed it, hold review-by date | Phase 7 |
| `batch_finished` | system | count by action, total released, bound violations from the independent re-check | Phase 7 |
| `approved` / `rejected` | human | approver (required), amount, hash of the decision they saw / reason | Phase 8 |
| `payout_intent` / `payout_sent` / `payout_failed` / `payout_confirmed` | system | idempotency key, amount, gateway reference or error | Phase 9 |
| `kill_switch` | human | who set it and why | Phase 8 |

Only a person approves, rejects or stops payouts; only the model proposes.
A test checks this mapping.

`invoice_history(session, invoice_id)` returns one invoice's events in order,
for example `matched → resolver_proposed → verified → decided`.

## One batch

`invoiceguard run --batch N [--arm ...]` (or `pipeline.run_batch`):

1. Refuses the held-out batch before reading any of its files (unless `--final`).
2. Matches, runs the arm (model arms only **replay** saved replies; the command
   never calls an API), applies the policy and bounds.
3. Writes the whole batch's events in **one transaction**: the log never holds
   half a batch. A missing saved reply stops the run before anything is written.
4. Verifies the whole chain and prints the result.

Nothing is approved or paid here; that is Phases 8 and 9.

## Two writers at once

`append_event` reads the last row, then writes after it. If two writers read
the same last row, the unique `prev_hash` refuses the second. `write_atomically`
rolls that writer's whole batch back and runs it again from the new end of the
chain, after a short random wait (up to 30 tries, then `AuditWriteFailed`).
Only a lost race is retried ("UNIQUE" on `audit_log`, or "database is
locked"); any other error is raised at once.

On SQLite the file lock usually stops the second writer before the unique
check is reached; the unique column is the guard that holds on any database.

## Tested

- Every event type has a schema and a known actor; humans own approve, reject
  and kill switch.
- Bad events are refused and leave the log empty.
- A stale second writer gets `IntegrityError`; the chain stays whole.
- 8 threads × 25 events through `write_atomically` on a file database:
  200 events, one unbroken chain, none lost or doubled.
- A write that crashes halfway leaves nothing; a non-race error is not retried;
  a writer that always loses gives up and leaves nothing.
- Batch 1 with rules only: 2 × 200 + 2 = 402 events, chain verified; batch 2
  appended to the same log: 804 events, verified.
- A model arm writes `resolver_proposed` and `verified` for every model call; a
  fake model that calls everything "matched" is stopped by the verifier, and
  its trail ends in `ESCALATE`. Arm 3 (no verifier) writes no `verified` event.
- The held-out batch is refused and nothing is written.

## Limits

- One SQLite file. The retry is built for a few writers, not heavy traffic.
- The hashes show the log wasn't changed after it was written. They don't stop
  someone who controls the database from rewriting the whole log and every hash
  after it. Sending the latest hash somewhere else (a sealed checkpoint) would
  close that gap; it is not built.
- Timestamps come from the writer's clock and aren't checked.
