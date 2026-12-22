# Approval queue (Phase 8)

> Demo, not tax advice. Synthetic data only. Nothing here pays anyone.

A person approves every payout. The agent can only propose; this queue is the
gate between a proposal and money.

Code: [`approval/queue.py`](../src/invoiceguard/approval/queue.py) (the rules),
[`api.py`](../src/invoiceguard/api.py) (the HTTP routes).

## How a batch reaches the queue

`invoiceguard run --batch N` decides the batch and, in the same transaction as
its audit events, queues every decision with a **review document**: exactly
what the reviewer sees (invoice number, date, GSTIN, total, taxable value,
tax, status, action, amount to release, amount held, hold review-by date,
legal basis, the bounds that changed it).

- A decision that releases money is `pending`: it needs a person.
- BLOCK, ESCALATE, or anything releasing ₹0 is `no_payout`: shown, never approvable.
- Re-running a batch replaces items nobody has decided yet. Approved and
  rejected items are left as they are.

Batch 1, rules only: 200 decisions queued, **175 pending** (146 release in
full, 29 release with GST held), 25 with no payout (8 block, 17 escalate).

## The web app (22 Dec 2026)

`uv run fastapi dev`, then open http://127.0.0.1:8000.

![Overview](img/overview.jpg)

- **Overview:** GST held and why, what was stopped, who decided, holds that need a look.
- **Payments:** the queue, and one payment with the books next to GSTR-2B, the AI's answer and its code checks. J and K move through the list.
- **Suppliers:** who has not filed, how much GST is held, and a drafted message to copy.
- **Activity:** the audit log and whether its chain is intact.

Plain HTML, CSS and JavaScript in [`ui/`](../src/invoiceguard/ui/), served by the
same app. It holds no rules: it calls the routes below, so B8 still has one
approval route.

- **It shows the whole review document,** because the approval's hash covers all
  of it. A test fails if a field is left off the screen.
- **No "approve all", and no jump to the next invoice.** Each payout is approved
  on its own, and a double click can't approve one nobody read.
- **It reloads after every action** and shows what the server holds. If a decision
  changed or someone else made it, the refusal is shown.
- **How it was decided:** the audit trail in words, including what the AI said and
  which code checks refused it.
- **Untrusted text stays text.** Invoice text and AI output are never inserted as
  HTML (tested). The page runs only its own scripts and can't be framed by another site.
- It can't pay. Paying stays a separate command.

## Signing in

`uv run invoiceguard add-user --name "Your name"` makes an account (`--viewer` for one that can only look). The password is typed at a hidden prompt.

- Everything about a batch needs a signed-in person; a test reads the route list and fails if a new route is open.
- Passwords are salted scrypt hashes. A session cookie lasts 8 hours, scripts can't read it, and only its hash is stored.
- Five wrong passwords lock that name for 15 minutes. A wrong name and a wrong password get the same answer.
- Two accounts can't have the same name in other letters or spacing.
- Requests sent from another website are refused.

**The public demo** (`invoiceguard demo`) has no passwords: visitors pick a made-up person, and each gets a private copy of the database, so nobody sees another visitor's clicks or words.

## Held GST, a month later

`uv run invoiceguard follow-up --batch 1` checks the paid invoices whose GST is still held against next month's GSTR-2B, as a new batch (101, then 102).

![Follow-up](img/follow-up.jpg)

- It has no rules of its own: the same matcher, limits, approval, executor and audit log apply, and earlier payments count as already paid.
- GST that is now safe waits for approval. The rest stays held, or goes to a person after its review date (B10).
- An invoice already waiting for approval is not queued again, and if the first payment came back, the GST is refused.
- **Made-up part:** a seeded coin decides which suppliers fix their filings (60%). It says nothing about real suppliers. A real run would load the next GSTR-2B.

## Large payments need two people (bound B11)

Above ₹5 lakh (`second_approval_above` in `settings.yaml`), the first approval is
recorded and pays nothing. A different person must approve the same decision.

- The same name is refused, whatever its case or spacing.
- If the decision changes in between, the first approval is forgotten.
- The executor checks it again right before paying, on its own.
- Both names come from signed-in accounts, never from the request.

## Records shown beside a decision

The books and GSTR-2B rows come from the batch's own files, not from the approved
document, so the hash does not cover them. If the files changed since the decision,
the app says so and shows nothing. A batch that was never queued is not read, which
keeps the held-out batch closed.

## Routes

The API's own page is http://127.0.0.1:8000/docs.

| Route | What it does |
|---|---|
| `GET /batches/{batch}/queue` | Every item with its document, its hash and its state; the kill switch if set |
| `GET /batches/{batch}/context` | Buyer, period, suppliers and what each has filed |
| `GET /batches/{batch}/invoices/{invoice_id}/evidence` | The books and the GSTR-2B rows for one invoice |
| `GET /audit/events` | A batch's audit events, newest first, in pages |
| `GET /batches` | The batches decided so far |
| `GET /batches/{batch}/payouts` | What happened to each approved payout |
| `GET /batches/{batch}/invoices/{invoice_id}/history` | One invoice's audit events, oldest first |
| `POST /webhooks/razorpayx` | RazorpayX's signed status updates ([payouts.md](payouts.md)) |
| `POST /decisions/{id}/approve` | `decision_hash`, `release_paise`. **The only way to approve.** |
| `POST /decisions/{id}/reject` | `decision_hash`, `reason` |
| `POST /batches/{batch}/kill` | `reason`. Stops all approvals (and, in Phase 9, payouts) for the batch |
| `GET /audit/verify` | Re-checks the whole audit chain |
| `GET /health` | Liveness and the disclaimer |

Errors: 404 for an unknown item, 409 for a request that is valid but not
allowed now (stale, already decided, no payout, kill switch), 422 for a bad
body (a name in it, a malformed hash, a zero amount).

## An approval covers exactly what was shown

The `decision_hash` is the SHA-256 of the review document. To approve, the
reviewer sends back the hash and the amount they saw. The approval is refused
(409) and nothing is written if:

- the decision changed after it was shown (for example, a re-run lowered the
  amount): the hashes differ, so the reviewer must reload and look again;
- the amount sent is not the amount shown;
- the stored document was edited in the database behind the queue's back: it
  no longer matches its own hash;
- the item is already approved or rejected, or moves no money;
- the batch's kill switch is set.

An approval creates one `ApprovedInstruction` (the thing Phase 9 pays out)
with the exact amount, the approver and the hash, and writes an `approved`
audit event that **stores the review document itself**. A rejection writes a
`rejected` event with the reason.

## Kill switch (bound B6, approval side)

`POST /batches/{batch}/kill` records who stopped the batch and why, and writes
a `kill_switch` audit event. After it, no item in that batch can be approved.
Setting it again changes nothing (one event, the first reason kept). A
rejection is still allowed, because it moves no money. Phase 9's executor
checks the switch again right before each payout.

## Bound B8: only a person, through one route, approves

Three tests, after v1's H5 test:

1. **Every other route** is called (queue, reject, kill, verify, health). The
   approved list stays empty. The test reads the API's own route list, so a
   new route fails it until it is added on purpose.
2. **Every other function** in the queue, and the pipeline itself, are called.
   The approved list stays empty.
3. **Statically**, an `ApprovedInstruction` is built only in `approval/queue.py`,
   `queue.approve(` is called only from `api.py`, and nothing imports
   `approve` under another name.

Then the approval route approves one item, and exactly one instruction exists.

## Limits

- **One factor.** A password, no one-time code. Wrong-password counts are kept in memory, so a restart clears them.
- **Accounts are made on the server** (`add-user`), so whoever runs the server can make two for themselves.
- **The demo keeps the newest 100 visitor copies.** Someone opening many could push others out; they would only have to start again.
- ESCALATE items are shown but can't be resolved here; a person handles them
  outside the system and the batch is re-run.
- Approving doesn't re-run the bounds: they were applied when the batch was
  decided, and the executor re-checks them right before paying ([payouts.md](payouts.md)).
