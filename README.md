# InvoiceGuard

**A payables agent that won't release a vendor's GST money until the input tax credit is safe, and proves how often it's right.**

AI proposes, code verifies, a human approves every payout.

> **Demo, not tax advice.** Synthetic data and public information only. Not affiliated with Razorpay, GSTN or any government body. Part of the GST configuration is **not yet verified** against official sources ([checklist](docs/gst_verification_checklist.md)).

**Status (12 Dec 2026):** version 2 is being built, one phase at a time, from [PLAN.md](PLAN.md). **Phases 0 (setup), 1 (synthetic data), 2 (deterministic matcher) and 3 (evaluation harness, rules-only baseline) are done. Phase 4 (LLM resolver) is done: a live 10-invoice pilot on Groq's free tier got 7 statuses right and sent the other 3 to a person, at $0. Phase 5 (verifier) is done: on batches 1–2 it passes all 400 right answers and none of 5,018 wrong statuses. Phase 6 (policy and hard limits) is done: seven hard bounds on money, each tested, with 0 violations on batches 1–2. Phase 7 (audit log) is done: every step of a batch is written to the hash-chained log in one transaction, and the chain verifies after each batch (402 events for batch 1). Phase 8 (approval queue) is done: a person approves each payout through one API route, quoting the hash of exactly what they were shown; a kill switch stops a batch; bound B8 (nothing else can approve) is tested. Phase 9 (payouts) is done: the executor pays each approved payout once, through a simulated ledger or RazorpayX test mode, writes ahead before every call, re-checks the bounds and the kill switch right before paying, and resumes after a lost reply, an outage or a crash without paying twice. RazorpayX is not yet tried live (no test keys). Phase 10 (failure demo) is done: an outage, a lost reply and the kill switch are handled, and in 100 seeded runs that crash at random points (131 failures fired) no invoice was paid twice, none was overpaid, and the audit chain verified every time ([eval/failure_demo.md](eval/failure_demo.md)). Phase 11 (final evaluation on held-out batch 3) is next.** Arms 2 to 4 have only the pilot's replies saved, not a full batch, so the report shows them as not run. [eval/report.md](eval/report.md) is a draft on the development batches only, so it is not a result. The headline numbers from the held-out batch, and the one command that reproduces them, will go here when the final evaluation runs (Phase 11).

**How v2 will work** (details in [PLAN.md](PLAN.md), Part 3):
1. A deterministic matcher compares the purchase register with GSTR-2B.
2. An LLM (Groq's free tier by default, or Claude; structured output, three read-only tools, hard per-run limits) handles only what the matcher can't settle.
3. Code verifies every proposal.
4. A written policy maps the result to release in full, release with the GST held, block, or escalate.
5. A person approves every payout, which then goes out with an idempotency key.
6. Every step is written to a hash-chained audit log.

## Run it

```bash
uv sync                      # Python 3.12; light install (no GPU or OCR stack)
uv run invoiceguard doctor   # checks Python, config, disk, Ollama, API keys
uv run invoiceguard generate # writes the 3 synthetic batches to data/synthetic/v2
uv run invoiceguard match --batch 1  # rule-based matching; refuses held-out batch 3
uv run invoiceguard evaluate         # scores the arms built so far; writes eval/report.md
uv run invoiceguard pilot            # model cost guess before spending; calls nothing
uv run invoiceguard pilot --live     # live pilot on Groq's free tier (needs GROQ_API_KEY in .env)
uv run invoiceguard pilot --replay   # the pilot from saved replies, with the verifier's verdicts (free)
uv run invoiceguard run --batch 1 --arm rules_only  # decide a batch, write its audit trail, verify the chain
uv run invoiceguard pay --batch 1  # pay what a person approved (simulated ledger; once each)
uv run invoiceguard demo-failure   # outage, lost reply, kill switch, 100 random crashes; writes eval/failure_demo.md
uv run fastapi dev           # approval queue API at http://127.0.0.1:8000/docs (approves; never pays)
uv run pytest                # all tests; no network, no API key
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
| `payouts/` | The executor (write-ahead, re-checks, resume, confirm), the gateway interface, the simulated ledger and the RazorpayX test-mode gateway ([docs/payouts.md](docs/payouts.md)) |
| `config.py`, `settings.py`, `doctor.py`, `cli.py` | Validated config, date-aware GST rate table, environment checks, command line |

The remaining v2 module (`ui`) are added phase by phase.

## Version 1 (tag `v1.0`)

Version 1 was a GST invoice checker: OCR on scanned invoices, 8 exact GST rules, PO and bank matching, a calibrated LightGBM risk score, a misread-vs-real-error verdict and a review screen. Its code is complete at the git tag `v1.0` (`git checkout v1.0`). Its plan and pre-registered protocol are in [PLAN_v1.md](PLAN_v1.md), and its reports are in [docs/v1/](docs/v1/). The numbers below are v1's and describe v1's code, not v2's.

### Results

Synthetic data, development numbers. The `test` split holds 10 suppliers and 4 layouts never used for training or tuning, and it was scored once, at the end of week 4. Each report records the commit it ran on. Brackets are 95% intervals: Wilson for proportions, bootstrap for PR-AUC.

**Reading the invoice** ([extraction_test.md](docs/v1/results/extraction_test.md))

| Input | Header fields read correctly | Line-item cells |
|---|---|---|
| Text PDFs, pdfplumber (949) | 100.0% | 100.0% |
| Clean images, PaddleOCR, seen / unseen layouts | 97.0% / 99.7% | 99.9% / 99.9% |
| Mildly noisy images, PaddleOCR | 93.9% / 96.3% | 74.4% / 71.3% |
| Heavily noisy images, PaddleOCR | 22.8% / 60.3% | 0.0% / 6.4% |

**Checking it** ([rules_test.md](docs/v1/results/rules_test.md), [matching_test.md](docs/v1/results/matching_test.md))

| Measure (test split) | Result |
|---|---|
| Recall per hard error type, true fields | 100% for 8 of the 9 types in this split; PRICE_ANOMALY 96.0% [80.5-99.3] |
| Clean invoices that raise nothing, rules + matching | 99.9% [99.6-100.0] |
| Right purchase order found (top 1) | 99.9% [99.6-100.0] |
| Paid invoices matched to exactly the right bank payments | 99.3% [98.8-99.6] |
| Image invoices sent to a person because OCR wasn't confident | 64.6% [61.6-67.5] |
| Clean image invoices checked automatically that raise nothing | 99.3% [97.3-99.8] |

**Ranking risk** ([risk_test.md](docs/v1/results/risk_test.md)): PR-AUC on unseen suppliers

| Errors | Rules | Rules + matching | + logistic regression | + LightGBM |
|---|---|---|---|---|
| All | 0.460 | 0.579 | 0.769 | **0.886** [0.866-0.904] |
| Soft patterns only | 0.213 | 0.288 | 0.539 | **0.748** [0.713-0.785] |

**Pre-registered hypotheses** ([PLAN_v1.md, Part G3](PLAN_v1.md))

| | Hypothesis | Result |
|---|---|---|
| H1 | Arithmetic rules flag ≥ 70% of image invoices where OCR changed a number | **Fail:** 27.2% [22.8-32.0]. Most misreads leave a field unreadable, so the sums can't be checked. The confidence gate catches those: 99.7% [98.4-100.0] are flagged or sent to a person (1 of 357 slipped through). |
| H2 | On soft patterns, LightGBM beats rules + matching (PR-AUC interval excludes 0) | **Pass:** +0.461 [+0.424 to +0.493] |
| H3 | Calibration error (ECE) ≤ 0.05 after calibration | **Fail:** 0.133. Calibrated on known suppliers, the scores under-state risk for new ones. The screen says so next to every score. |
| H4 | Explanations pass automatic number and citation checks | **Partly run:** explanations are fixed sentences that contain no numbers of their own (tested). Legal citations are left out until verified, so there was nothing to cite-check. |
| H5 | Only the human decision route can approve | **Pass:** a test calls every other route and finds nothing approved; one function sets "approved" and only that route calls it. |

Error types never seen in training (`heldout_type`, 143 invoices): every invoice raised a finding ([matching_heldout_type.md](docs/v1/results/matching_heldout_type.md)). This comes from the rules, not from the model generalising.

**Telling misreads from real errors** ([verdict_val.md](docs/v1/results/verdict_val.md), validation split): 201 findings on 165 scanned invoices. **No real error was called a misread** (0 of 31 [0.0-11.0]) and no OCR misread was blamed on the supplier (0 of 170 [0.0-2.2]). It labelled 62.9% of misreads and 61.3% of real errors correctly; the other 37.3% stay *unsure* for a person to decide. Every finding is listed in [verdict_val_findings.csv](docs/v1/results/verdict_val_findings.csv). One of the 165 second readings timed out and counts as unsure.

### Limitations

- **Synthetic data flatters every number.** One person wrote both the generator and the checks, and the soft patterns are simple. The test split shows the gap: PR-AUC is 0.996 on validation suppliers and 0.886 on new ones. Nothing has been tried on real invoices yet.
- **Scans are the weak spot.** Heavily noisy images are mostly unreadable, and about 65% of image invoices go to a person before any check runs. Tesseract is too weak to check anything automatically.
- **The risk score ranks better than it measures.** H3 failed. At the 0.5 threshold, the model flags only 27% of soft-pattern invoices from new suppliers. Treat the score as an ordering, not a probability.
- **The verdict re-reads header fields only.** Findings that rest on line items are never called "real", and two readers can make the same mistake. It was measured before the confidence gate, to have enough findings. After the gate, few findings on scans remain, so in practice it is a hint for the reviewer, not a filter.
- **GSTIN repair can hide a wrongly printed GSTIN.** On one validation scan, the repair "fixed" an invalid check character so the GSTIN passed its checksum. Repaired values always go to a person, and the screen shows the printed text next to the repaired value, but the repair itself can't tell a misread from a misprint.
- **GST configuration is partly unverified** (see the checklist). There are no legal citations yet, and the rules don't cover credit notes, reverse charge, exports or multi-page invoices ([non-goals](PLAN_v1.md)).
- **Demo-grade service.** One reviewer, localhost, no login, one upload at a time.

## Documents

- [PLAN.md](PLAN.md): v2 plan (verified payables agent): corrections to the brief, modules, bounds, evaluation protocol, build order
- [PLAN_v1.md](PLAN_v1.md): v1 plan, evaluation protocol, build order and progress log
- [docs/data.md](docs/data.md): the v2 synthetic data: batches, files, case mix, seen and unseen forms, limits
- [docs/evaluation.md](docs/evaluation.md): the evaluation harness: arms, the rules-only baseline, metrics, development results and their limits
- [docs/resolver.md](docs/resolver.md): the LLM resolver: read-only tools, the proposal schema, the reply cache, and cost before spending
- [docs/verifier.md](docs/verifier.md): the verifier: every check, what testing found, and its measured results
- [docs/approval.md](docs/approval.md): the approval queue: routes, why an approval covers only what was shown, the kill switch, the B8 tests, limits
- [eval/failure_demo.md](eval/failure_demo.md): the handled-failure demo's results, written by `invoiceguard demo-failure`
- [docs/payouts.md](docs/payouts.md): payouts: the gateway interface, the idempotency key, states, write-ahead, resume, what was measured, limits
- [docs/audit.md](docs/audit.md): the audit log: event types, one batch in one transaction, two writers at once, limits
- [docs/policy.md](docs/policy.md): the payout policy: the action table, the hard bounds, and each legal citation with how it was checked
- [eval/report.md](eval/report.md): the report itself (draft until the held-out run)
- [docs/matcher.md](docs/matcher.md): the deterministic matcher: number normalisation, order of checks, reason codes, dev-batch results
- [docs/gst_verification_checklist.md](docs/gst_verification_checklist.md): GST config still to verify
- [docs/v1/](docs/v1/): v1 write-up, demo script, API notes, data notes, setup and results
- [RESEARCH.md](RESEARCH.md): existing tools and benchmarks (v1 research) · [FIELDWORK_GUIDE.md](FIELDWORK_GUIDE.md): questions for chartered accountants

## Privacy

Local mode is the default. `data/private/` is git-ignored and refused by every cloud provider in code (tested). v2 uses synthetic data only.

## Licence

[MIT](LICENSE). The code is free to reuse. The synthetic data it generates describes no real company, and nothing here is tax or legal advice.
