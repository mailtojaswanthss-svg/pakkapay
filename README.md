# PakkaPay

**A payables agent that won't release a vendor's GST money until the input tax credit is safe, and measures how often it's right.**

AI proposes, code verifies, a human approves every payout.

In India a *pakka bill* is a proper tax invoice, and *pakka* means certain. The code, commands and older documents still use the project's first name, `invoiceguard`.

> **Demo, not tax advice.** Synthetic data and public information only. Not affiliated with Razorpay, GSTN or any government body. Part of the GST configuration is **not yet verified** against official sources ([checklist](docs/gst_verification_checklist.md)).

## The problem

A business pays its supplier ₹1,18,000: ₹1,00,000 for goods and ₹18,000 GST. It expects to claim that ₹18,000 back as input tax credit. If the supplier never reports the invoice or never pays the tax, the credit is lost, and the money has already gone. Finance teams check this by hand, matching their purchase register against GSTR-2B.

PakkaPay does that check before the payout. It decides whether to pay in full, pay but hold the GST, block a duplicate, or ask a person.

```mermaid
flowchart LR
    A[Purchase register<br/>+ GSTR-2B] --> B[Matcher<br/>rules only]
    B -->|settled| E[Policy<br/>+ hard bounds]
    B -->|unresolved| C[LLM proposes<br/>read-only tools]
    C --> D[Verifier<br/>12 code checks]
    D -->|passes| E
    D -->|fails| H[Person decides]
    E --> F[Approval queue<br/>a person approves]
    F --> G[Payout executor<br/>one key, one payout]
    G <-->|calls and signed webhooks| R[RazorpayX test mode<br/>or simulated ledger]
```

Every step is written to a hash-chained audit log.

![Overview: ₹2,61,922.22 of GST held on 30 invoices, and where ₹1.36 crore of invoices goes](docs/img/overview.jpg)

![One payment: pay ₹51,825.60, hold ₹2,591.28, with the books next to GSTR-2B](docs/img/payment.jpg)

*Synthetic data. How it compares with RazorpayX, ClearTax, Ramp and BILL: [docs/comparison.md](docs/comparison.md).*

## Results

**The final test.** 200 invoices were locked away while the rules were tuned, 25 of them with kinds of mistakes the rules had never met. Every setting was frozen on 22 Dec 2026, and this batch was scored once, on 23 Dec 2026 ([eval/report_final.md](eval/report_final.md)):

| 200 unseen invoices | Right | Sent to a person | GST released too early |
|---|---|---|---|
| **Rules only** | **198** (99.0% [96.4–99.7]) | 13 | **₹0** |
| Rules + LLM | 192 | 18 | ₹8,833.84 on 1 invoice |
| Rules + LLM + verifier | 189 | 21 | ₹8,833.84 on 1 invoice |
| LLM only on what the full rules can't settle, + verifier (the default) | 198 (99.0% [96.4–99.7]) | 12 | ₹8,833.84 on 1 invoice |

**What this says, plainly:**
- **The rules did the work, and they held up** on mistakes they had never seen.
- **The LLM did not help on this test.** It saved one invoice from going to a person, and got that one wrong. The supplier charges the same price on every bill, and the LLM matched bill PSP00202 to PSP00212, a delivery three days later. Every value it quoted was true, so the code checks passed it.

**Fixed afterwards, and scored a second time.** The checks now ask for the same date before calling a different number a typo. On the same 200 invoices the default then gets 198 right, sends 13 to a person and releases **₹0** too early ([eval/report_final_2.md](eval/report_final_2.md)). That second score is weaker evidence: I had already seen the mistake it fixes. The first score is the honest one. All five hypotheses, including the three that failed, are in [docs/evaluation.md](docs/evaluation.md#final-test-batch-3-scored-once).

**Other measurements:**

| What | Result | Where |
|---|---|---|
| Rules alone on the 400 development invoices | 390 right (97.5% [95.5–98.6]), ₹0 released too early. The rules were tuned on these, so a high score is expected | [eval/report.md](eval/report.md) |
| Verifier, on made-up proposals | passed all 400 right answers, none of 5,018 wrong statuses, and none of 2,268 wrong rows (9 before the fix above) | [docs/verifier.md](docs/verifier.md) |
| Crash test: 100 seeded runs, 131 failures injected, simulated bank | 0 invoices paid twice, 0 overpaid, audit chain intact | [eval/failure_demo.md](eval/failure_demo.md) |

<details><summary>Development batches, every design</summary>

| Out of 200 invoices each | Batch 1 right | sent to a person | Batch 2 right | sent to a person |
|---|---|---|---|---|
| Rules only | 195 | 17 | 195 | 18 |
| Rules + LLM | 191 | 19 | 189 | 24 |
| Rules + LLM + verifier | 187 | 25 | 187 | 26 |
| LLM only on what the full rules can't settle, + verifier | 196 | 16 | 196 | 17 |

Every design released ₹0 too much on these two batches. That did not carry over to the final test.
</details>

**Not done yet:**
- RazorpayX has not been called for real: there are no test keys yet. It is tested against a mock built from Razorpay's docs.
- The browser demo is not hosted yet. It runs on your machine, or from the Docker image.

## Design choices worth a look

- **The model has no hands.** Its three tools only read, and only about one invoice. Payouts live in a separate executor behind human approval.
- **An approval covers only what was seen.** The approver quotes the hash of the review document. If the decision changed since, the approval is refused.
- **"No answer" is not "failed".** After a timeout, the payout may have gone out. The executor writes its intent first, looks the payout up by its key, and only then retries with the same key ([docs/payouts.md](docs/payouts.md)).
- **A paid payout can come back.** RazorpayX can move a payout from `processed` to `reversed`. Signed webhooks catch that even when they arrive twice or out of order.
- **The baseline is strong on purpose.** The LLM has to beat good rules, not a straw man.

## Run it

**See it in one minute:** `uv sync`, then `uv run invoiceguard demo`, and open http://127.0.0.1:8000. Pick a made-up person; no password. (Or `docker build -t pakkapay . && docker run --rm -p 8000:8000 pakkapay`.)

To host it free on Render: New, Blueprint, pick this repo. [render.yaml](render.yaml) does the rest and no secret is needed. A free service sleeps after 15 idle minutes, so the first visit takes about a minute.

To run each step yourself (no API key or network needed after `uv sync`):

```bash
uv sync                                             # Python 3.12
uv run invoiceguard generate                        # the 3 synthetic batches
uv run invoiceguard evaluate                        # score the arms; writes eval/report.md
uv run invoiceguard run --batch 1 --arm rules_only  # decide a batch and queue it for approval
uv run invoiceguard add-user --name "Your name"      # your account; asks for a password
uv run fastapi dev                                  # sign in at http://127.0.0.1:8000
uv run invoiceguard pay --batch 1                   # pay what was approved (simulated ledger)
uv run invoiceguard follow-up --batch 1             # a month later: is the held GST safe now?
uv run invoiceguard demo-failure                    # outage, lost reply, kill switch, 100 crashes
uv run pytest                                       # all tests
```

Also: `doctor` checks the setup, `match` runs the matcher alone, and `pilot` estimates model cost before spending (`--live` needs a free `GROQ_API_KEY`).

### Check your own books

Give it your purchase list (CSV) and the GSTR-2B JSON from the GST portal. Everything stays on your computer, only plain rules are used, and nothing is paid. It asks about what GSTR-2B doesn't say, and never guesses. **It has not been tried on a real portal file yet.** An example to try is included: [docs/own_books.md](docs/own_books.md).

```bash
uv run invoiceguard check-books --name "Your business" --purchases purchases.csv --gstr2b gstr2b.json
uv run invoiceguard open-books
```

## Synthetic data

Three seeded batches of 200 invoices across 25 vendors. Batch 3 is held out: it is never tuned on and is scored once. The same seed always gives byte-identical files. The case mix per batch is exact, not cherry-picked:

| Clean | Missing from 2B | GSTR-1 filed, not 3B | Number typo | Rounding gap ₹1–10 | Tax mismatch | Duplicate | Wrong GSTIN | Split / credit note |
|---|---|---|---|---|---|---|---|---|
| 120 | 16 | 10 | 12 | 10 | 8 | 8 | 8 | 8 |

Each batch also has 3 GSTR-2B rows the buyer never booked. 3 vendors bill one fixed contract price, and 2 of those unbooked rows are their deliveries, so matching on amount alone can pick the wrong row. In batch 3, 25 of the hard cases use forms never seen in batches 1 and 2. Details, file layout and what the data doesn't cover: [docs/data.md](docs/data.md).

## Code map (what exists today)

| Path (`src/invoiceguard/`) | What it does |
|---|---|
| `domain.py` | Shared records (purchase invoice, GSTR-2B row, filing, payout) with money as integer paise |
| `data_gen/` | Seeded generator: vendors, the planted cases, right answers kept apart in `truth/` |
| `matcher/` | Deterministic matching against GSTR-2B with reason codes; the rest is `UNRESOLVED` with candidate rows ([docs/matcher.md](docs/matcher.md)) |
| `rules/gstin.py` | GSTIN format and mod-36 check character (property-tested) |
| `db/` | SQLAlchemy models, Alembic migrations, hash-chained append-only audit log; `events.py` holds the typed audit events, `write_atomically` the safe retry for two writers ([docs/audit.md](docs/audit.md)) |
| `guards.py` | Private data never goes to a cloud model; results aren't published on unverified GST config |
| `agent/` | LLM resolver: three read-only tools scoped to one invoice, a checked JSON proposal, a reply cache for key-free replay, the cost pilot, Groq (free, default) or Claude behind hard per-run limits ([docs/resolver.md](docs/resolver.md)) |
| `verifier/` | Code re-checks every model proposal against the stored data (12 checks, every failure reported); a failure goes to a person ([docs/verifier.md](docs/verifier.md)) |
| `llm/base.py` | v1's interface for local LLM backends (Ollama) |
| `evaluation/` | Rules-only arms, model arms 2 and 3, scoring against the right answers, `eval/report.md` written from code ([docs/evaluation.md](docs/evaluation.md)); Wilson intervals in `stats.py` |
| `policy/actions.py` | The action table: status → release in full, release with GST held, block, escalate, each with its legal basis |
| `policy/bounds.py` | The hard bounds on money (B1–B5, B9, B10): `apply_bounds` escalates what would break one; `violations` re-checks independently. [docs/policy.md](docs/policy.md) |
| `pipeline.py` | One batch end to end: match, decide, bound, write the whole audit trail in one transaction, verify the chain |
| `approval/queue.py`, `api.py` | The approval queue: review documents with their hash, approve/reject (named person, exact amount), kill switch; FastAPI routes ([docs/approval.md](docs/approval.md)) |
| `ui/`, `review_data.py` | The web app (overview, payments, suppliers, activity): plain HTML, CSS and JavaScript over the API, no build step; and the read-only records it shows |
| `auth.py` | Accounts, passwords (scrypt), sign-in sessions, roles |
| `books/` | A business's own files: reads the CSV and the GSTR-2B JSON, asks what they don't say, sets aside what rules can't judge ([docs/own_books.md](docs/own_books.md)) |
| `followup.py` | Held GST a month later, run as a new batch through every same check |
| `demo_site.py`, `demo_seed.py` | The public demo: made-up people and a private copy of the data per visitor |
| `payouts/` | The executor (write-ahead, re-checks, resume, confirm), `states.py` (what each gateway answer means), signed RazorpayX webhooks, the gateway interface, the simulated ledger and the RazorpayX test-mode gateway ([docs/payouts.md](docs/payouts.md)) |
| `config.py`, `settings.py`, `doctor.py`, `cli.py` | Validated config, date-aware GST rate table, environment checks, command line |


## Version 1

Version 1 was a GST invoice checker with OCR and a risk model. It is kept at the git tag `v1.0`, and its results, including the two hypotheses that failed, are in [docs/v1/RESULTS.md](docs/v1/RESULTS.md).

## Documents

- [PLAN.md](PLAN.md): v2 plan (verified payables agent): corrections to the brief, modules, bounds, evaluation protocol, build order
- [PLAN_v1.md](PLAN_v1.md): v1 plan, evaluation protocol, build order and progress log
- [docs/data.md](docs/data.md): the v2 synthetic data: batches, files, case mix, seen and unseen forms, limits
- [docs/evaluation.md](docs/evaluation.md): the evaluation harness: arms, the rules-only baseline, metrics, development results and their limits
- [docs/resolver.md](docs/resolver.md): the LLM resolver: read-only tools, the proposal schema, the reply cache, and cost before spending
- [docs/verifier.md](docs/verifier.md): the verifier: every check, what testing found, and its measured results
- [docs/architecture.md](docs/architecture.md): the whole design on one page, and why
- [docs/own_books.md](docs/own_books.md): checking your own purchase list and GSTR-2B: what it asks, refuses and leaves to you
- [docs/interview_guide.md](docs/interview_guide.md): the project in plain words, with likely questions
- [video/README.md](video/README.md): how the narrated video is made
- [docs/video_script.md](docs/video_script.md): a 5-minute walkthrough to say live, with likely questions
- [docs/comparison.md](docs/comparison.md): what RazorpayX, ClearTax, Ramp and BILL offer, and what is different here
- [docs/approval.md](docs/approval.md): the approval queue: routes, why an approval covers only what was shown, the kill switch, the B8 tests, limits
- [eval/failure_demo.md](eval/failure_demo.md): the handled-failure demo's results, written by `invoiceguard demo-failure`
- [docs/payouts.md](docs/payouts.md): payouts: the gateway interface, the idempotency key, states, write-ahead, resume, what was measured, limits
- [docs/audit.md](docs/audit.md): the audit log: event types, one batch in one transaction, two writers at once, limits
- [docs/policy.md](docs/policy.md): the payout policy: the action table, the hard bounds, and each legal citation with how it was checked
- [eval/report_final.md](eval/report_final.md): the final test, first score
- [eval/report_final_2.md](eval/report_final_2.md): the same test after the two fixes, a second look
- [eval/report.md](eval/report.md): the development batches
- [docs/matcher.md](docs/matcher.md): the deterministic matcher: number normalisation, order of checks, reason codes, dev-batch results
- [docs/gst_verification_checklist.md](docs/gst_verification_checklist.md): GST config still to verify
- [docs/v1/RESULTS.md](docs/v1/RESULTS.md): version 1's results and limits
- [docs/v1/](docs/v1/): v1 write-up, demo script, API notes, data notes, setup and results
- [RESEARCH.md](RESEARCH.md): existing tools and benchmarks (v1 research) · [FIELDWORK_GUIDE.md](FIELDWORK_GUIDE.md): questions for chartered accountants

## Privacy

Local mode is the default. `data/private/` is git-ignored and refused by every cloud provider in code (tested). `check-books` keeps your records there and nowhere else. Everything measured in this README uses synthetic data.

## Licence

[MIT](LICENSE). The code is free to reuse. The synthetic data it generates describes no real company, and nothing here is tax or legal advice.
