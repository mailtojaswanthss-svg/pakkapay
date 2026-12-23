# InvoiceGuard v2: verified payables agent (plan)

Status: **approved by the Owner on 12 Dec 2026 with the Part 9 defaults. Phases 0 to 10 are done; Phase 11 (final evaluation) is next. The live 10-invoice pilot ran on Groq's free tier on 12 Dec 2026 (7 of 10 statuses right, 3 escalated; see the progress log).** Version 1 (GST invoice checker with OCR, rules, matching and a risk model) is complete and recorded in [PLAN_v1.md](PLAN_v1.md).

Source brief: *InvoiceGuard upgrade plan for the Razorpay AI Buildathon* (11 Dec 2026), Track 4, AI Finance Controller.

> **Demo, not tax advice.** Synthetic data and public information only. Not affiliated with Razorpay, GSTN or any government body. Every legal line in the policy names its section or rule and must be checked against the official text before results are published.

**Principle:** AI proposes, code verifies, a human approves every payout.

**One-line pitch:** InvoiceGuard is a payables agent that won't release a vendor's GST money until the credit is safe, and it proves how often it's right.

---

## Part 0. What this plan corrects in the brief

The brief is strong on positioning and the eval harness. Checked against the repo and against Razorpay's and CBIC-related sources on 12 Dec 2026, these points needed fixing before any code is written.

| # | The brief says | Problem | This plan does |
|---|---|---|---|
| 1 | Ingest "Razorpay settlements/payouts" through the MCP server | **Settlements are money Razorpay pays *you* from your customers' payments (the sales side).** They don't tell you what you owe a vendor. | Read **past payouts** through the MCP server's `fetch_all_payouts` / `fetch_payout_by_id`, to work out what is still outstanding on each invoice and to stop double payment. Settlements are used only for the optional cash cap (stretch). |
| 2 | Execute payouts "via Razorpay's official MCP server" | Razorpay's MCP tools reference lists **only two Payouts tools, and both only read**. No MCP tool creates a payout. | **Reading goes through MCP. Paying goes through the RazorpayX Payouts REST API** (test keys, `X-Payout-Idempotency` header) or through the simulated ledger. Both sit behind one interface. |
| 3 | Python 3.11 | The repo already needs Python 3.12+ (`pyproject.toml`), and the Agent SDK supports it. | Stay on **3.12**. |
| 4 | Repo folder `eval/` | `eval` is a Python built-in. Naming a package after it works but is confusing to defend. | The code package stays `invoiceguard.evaluation`. `eval/` at the repo root holds only `report.md` and the LLM response cache. |
| 5 | Three actions: RELEASE_FULL, RELEASE_TAXABLE_HOLD_GST, ESCALATE | The brief's own case table needs actions these three can't express: "block the second payment" (duplicate) and "hold the difference" (tax mismatch). | Four actions: **RELEASE_FULL, RELEASE_WITH_GST_HOLD** (the hold amount is the full GST or just the difference), **BLOCK, ESCALATE**. |
| 6 | The LLM handles "invoice-number typos, rounding, wrong state code" | Most of these are **deterministic**. `INV-0042` vs `INV-042` is a normalisation rule. A ₹1–10 gap is a tolerance. A wrong state code is a GSTIN-prefix check. Sending them to the LLM makes rules-only look artificially weak, which makes the three-way comparison **rigged**. | Use a **strong rules baseline** (normalisation + tolerance + checksums). The LLM gets only what is genuinely ambiguous: split invoices, credit notes, several plausible candidate rows, and typos that normalisation can't fix (transposed digits, O/0, dropped characters). |
| 7 | Plant cases, then measure them | **Circularity.** The same person writes the generator and the matcher, so the matcher can end up tuned to exactly the planted patterns. | The held-out batch 3 also contains **unseen variants** of each case (new typo styles, new split patterns). They are reported as their own slice, next to the seen variants. This copies v1's `heldout_type` idea. |
| 8 | Three arms: rules only / LLM only, no verifier / full system | Comparing "LLM only" with "full" changes **two** things at once (adds rules *and* the verifier), so it can't show what the verifier alone adds. | Add a fourth arm: **rules + LLM, no verifier**. Full minus arm 4 = the verifier's value. Full minus arm 1 = the LLM's value. |
| 9 | Hold the GST "until the credit is safe" | **A hold has a legal clock.** Under Section 16(2) (second proviso) and Rule 37, the buyer must pay the supplier the value **plus tax** within 180 days of the invoice date, or reverse the ITC with interest. An open-ended hold can cost the buyer the same credit it was meant to protect. | Each hold gets a **review-by date** (default: invoice date + 150 days, configurable) and escalates automatically when that date arrives. |
| 10 | Failure demo: the payout API dies mid-batch | The case idempotency keys exist for is **"the request reached the server but the response was lost"**. A clean failure before the request is easy. Razorpay's docs also warn not to retry with a *new* key while the first payout is still processing. | Demo both failures: (a) the API is down, and (b) **the payout is done but the reply is lost**. Keys are deterministic, so a retry after a crash reuses the same key. |
| 11 | "Below a confidence threshold, escalate" | An LLM's self-reported confidence is **not calibrated**. v1 already saw calibration fail (H3, ECE 0.133). | Set the threshold on batch 2 only, and report how often proposals in each confidence band were actually right. The threshold is not the only safeguard: the verifier is. |
| 12 | 8–16 planted cases of each type per batch | Per-case precision and recall from about 10 examples have **wide uncertainty**. | Report every per-case rate with a Wilson 95% interval (v1's `evaluation/stats.py`), and never quote a per-case rate without it. |
| 13 | "Flask works too" | FastAPI is already in the repo and tested. | FastAPI only. |
| 14 | One Next.js page, "you already ship Next.js" | v1's review screen is Streamlit (an Owner decision), with AppTest coverage. A second language is one more thing to defend in front of the panel. | **Open decision D1** (Part 9). |
| 15 | Intake | Aggregator sites list **5 Sep 2026** as the close date, which has passed. Razorpay's own page shows no date and still links an "Apply now" form. The AI Builders page has an always-open form. | Week 0: the Owner confirms the form still accepts responses. The project is worth building either way (brief, "Verdict"). |
| 16 | "Agent Studio is built on the Claude Agent SDK" | This comes from press coverage (AIM). This plan has not verified it. | Don't rest the pitch on that claim. **Changed in Phase 4:** the resolver uses the Messages API, not the Agent SDK (Part 4.4 says why). |

**Known errors in the current repo (12 Dec 2026):**
- **Fixed in this change:**
  - `PLAN.md` had a stale status line ("weeks 1-3 done, rerun pending"). The file is now `PLAN_v1.md`, marked closed, and every link to it is updated.
  - The README's test count was stale: 219, now 222. All 222 pass, ruff and mypy are clean, and CI on GitHub is green.
- **Not fixed (needs the Owner or a later phase):**
  - Your local `main` branch is 19 commits behind GitHub. GitHub has the same commits as this branch.
  - This worktree has no `.env` file, so `doctor` reports Tesseract as missing. Your main checkout has one.
  - The `source_url` of the verified rates points to a third-party mirror of the gazette (`cdn.taxo.online`), not to CBIC or e-Gazette.
  - `state_codes.yaml` and 13 rate periods are still unverified.
  - `default-groups` installs the multi-GB OCR/GPU stack by default (fixed in Phase 0).

---

## Part 1. Keep, change, throw away (existing code → v2)

| Existing (v1) | Verdict | Why |
|---|---|---|
| `rules/gstin.py`: GSTIN format + mod-36 checksum, with property tests | **Keep as is** | The verifier's GSTIN check. It is already tested and you can already explain it. |
| `db/audit.py`: append-only, hash-chained audit log, with DB triggers | **Keep, extend** | Stronger than the brief asks for (tamper-evident, not just a table). New event types are added. A test for two concurrent writers is added before payouts go in (the chain assumes a single writer). |
| `db/models.py` + Alembic migrations (SQLite) | **Keep, add migration 0002** | New tables: batches, purchase invoices, 2B rows, filings, decisions, payout instructions, holds. |
| `api.py` + `review.py` + the H5 test ("only the human route can approve") | **Keep the pattern, new routes** | H5 becomes bound B8: no code path except the approval route can mark a payout approved. |
| `guards.py` (privacy guard, unverified-config guard) | **Keep** | It stops real data from reaching a cloud model, and stops results being published on unverified config. |
| `llm/base.py` `LLMProvider` | **Keep for v1; resolver is separate** | The resolver needs tool calls, so it has its own backend in `agent/backend.py` (Messages API, structured output). Ollama stays for offline development. **Changed 12 Dec 2026:** Groq's free tier is back as the resolver's default provider (in `agent/groq_backend.py`, behind the same interface), with hard per-run limits. |
| `generator/parties.py`, `catalog.py`, `config/hsn_rates.csv` | **Reuse** in the new `data_gen` | Vendors, valid GSTINs, HSN codes and rates already exist. |
| `evaluation/stats.py` (Wilson intervals, percentiles) | **Reuse** | Every rate in `eval/report.md` gets an interval. |
| v1 evaluation protocol (pre-registration, one look at the held-out set, commit hash per look) | **Reuse** | It is the strongest honesty signal for the panel. |
| `extraction/` (PaddleOCR, Tesseract, GSTIN repair), `verdict.py` | **Remove from main** (decision D2) | The brief takes structured inputs, and RazorpayX already does OCR intake. Multi-GB GPU dependencies make "one command reproduces everything" slow. |
| `risk/` (LightGBM + SHAP), `matching/po.py`, `matching/history.py` | **Remove from main** (D2) | Not part of the ITC→payout loop. The near-duplicate idea is re-implemented simply in the matcher. |
| `ui.py` (Streamlit review screen) | **Depends on D1** | Reuse its structure for the approval queue, or replace it with Next.js. |
| `docs/v1/results/*`, the write-up, the RESEARCH notes | **Keep** | They are v1's evidence, and they stay at the `v1.0` tag regardless. |

**D2, recommended: tag `v1.0`, then remove the v1-only modules from `main`.** The panel can pick *any file* to walk through, and a lean repo is one you can defend line by line. v1 stays complete at the tag, and it is still a separate portfolio piece.

---

## Part 2. Goals, non-goals, limits

**Goals.**
1. Close one finance-ops loop across a batch of 50+ invoices: month-end vendor payables checked against GST ITC.
2. Make every money action explainable, bounded, gated and audited, with one handled failure.
3. Publish measured accuracy on a held-out batch, compared against the baselines, with an honest exceptions list.

**Non-goals:** filing returns, claiming ITC in GSTR-3B, real vendor data, live-mode payouts, OCR, TDS/TCS deductions, reverse charge, imports, ISD, e-invoicing IRN checks, multi-currency.

**Limits we state up front:**
- The data is synthetic, so real GSTR-2B quirks (amendments, IMS pending invoices, late uploads) are only partly modelled.
- "Supplier filed GSTR-3B" is an input flag. We don't read it from the GST portal. (Phase 15 adds loading a business's own files; it asks a person for this.)

---

## Part 3. The loop and the architecture

```
 inputs (one batch)                                         every stage writes ──► audit log (hash-chained)
 ─────────────────
 purchase register ─┐
 GSTR-2B extract ───┼─► 1 MATCHER (rules) ──matched──────────────────────────┐
 filing status ─────┤        │ unresolved + candidate rows                     │
 past payouts (MCP)─┘        ▼                                                 ▼
                       2 RESOLVER (Claude, Messages API,    3 VERIFIER (code) ──fail──► exceptions (reason code)
                          read-only tools, JSON schema) ──►        │ pass
                                                                   ▼
                                                   4 POLICY + BOUNDS ──► RELEASE_FULL / RELEASE_WITH_GST_HOLD / BLOCK / ESCALATE
                                                                   │
                                                                   ▼
                                                   5 APPROVAL QUEUE (human, per line; kill switch per batch)
                                                                   │ approved
                                                                   ▼
                                                   6 PAYOUT EXECUTOR ── bounds re-checked ──► RazorpayX test API | simulated ledger
                                                                        (idempotency key; write intent before the call)
```

Exact matches skip the model. The model sees only what the matcher couldn't settle. Nothing the model says counts until the verifier passes it. **The bounds are checked twice:** once in the policy, and again in the executor just before money moves. A bug in one layer can't pay out on its own.

**Money is stored as integer paise everywhere**, never as floats: `0.1 + 0.2 != 0.3` in floating point. This is a one-line answer the panel will like.

---

## Part 4. Modules, schemas, and how each one is tested

Code lives in `src/invoiceguard/<module>/` and keeps v1's src layout. The brief's folder names map one-to-one: `data_gen/`, `matcher/`, `agent/`, `verifier/`, `policy/`, `payouts/`, `evaluation/` (report in `eval/`), `ui/`.

### 4.1 Schemas (Pydantic v2, all amounts are `int` paise)

| Model | Fields |
|---|---|
| `Vendor` | vendor_id, name, gstin, state_code, fund_account_id (test), per_vendor_cap_paise |
| `PurchaseInvoice` | invoice_id, batch_id, vendor_id, supplier_gstin, invoice_number, invoice_date, place_of_supply, doc_type (`INV`/`CRN`), original_invoice_number (credit notes), taxable_paise, cgst_paise, sgst_paise, igst_paise, total_paise |
| `Gstr2bRow` | row_id, return_period (`YYYYMM`), supplier_gstin, invoice_number, invoice_date, doc_type, taxable_paise, cgst/sgst/igst_paise, itc_available (bool) |
| `SupplierFiling` | supplier_gstin, return_period, gstr1_filed_on (date or null), gstr3b_filed_on (date or null) |
| `PriorPayout` | payout_id, vendor_id, invoice_id (from the payout reference/notes), amount_paise, status. Read from MCP or the ledger |
| `GroundTruth` | invoice_id, case_type, variant (`seen`/`unseen`), true_row_ids, correct_status, correct_action, correct_hold_paise, itc_at_risk_paise |
| `MatchResult` | invoice_id, status (`MATCHED_EXACT`, `MATCHED_TOLERANCE`, `NOT_IN_2B`, `DUPLICATE`, `GSTIN_INVALID`, `UNRESOLVED`), matched_row_ids, rule_hits, candidate_row_ids |
| `ResolverProposal` | invoice_id, proposed_status (`MATCHED`, `SPLIT_MATCH`, `CREDIT_NOTE_MATCH`, `NOT_IN_2B`, `SUPPLIER_3B_NOT_FILED`, `TAX_MISMATCH`, `DUPLICATE`, `WRONG_GSTIN`, `CANNOT_DECIDE`; the extra three let arm 2 cover every case), matched_row_ids, evidence: list of {field, invoice_value, row_id, row_value}, reason_code (enum), confidence (0–1) |
| `Verification` | invoice_id, passed, checks: list of {code, passed, detail}, final_status |
| `Decision` | invoice_id, action, release_paise, hold_paise, reason_codes, legal_basis, hold_review_by |
| `PayoutInstruction` | instruction_id, batch_id, vendor_id, invoice_id, amount_paise, idempotency_key, state, approved_by, approved_at, provider_payout_id |

There is no free text anywhere in the model's output. Every field is an enum, an id, a number or a quoted value, so the verifier can check all of it.

### 4.2 `data_gen`: seeded generator
- Faker + `random.Random(seed)`. 25 vendors, 3 batches of about 200 invoices. **Batch 1** is for development, **batch 2** for tuning (thresholds, prompts, tolerances), and **batch 3 is held out**: it is scored only at the final milestone.
- Planted mix per batch (realistic, mostly clean; the counts go in the README):

  | Case | Share | ≈ per batch | Correct action |
  |---|---|---|---|
  | Clean match | 60% | 120 | RELEASE_FULL |
  | Missing from 2B (no GSTR-1) | 8% | 16 | RELEASE_WITH_GST_HOLD (full GST) |
  | GSTR-1 filed, GSTR-3B not filed | 5% | 10 | RELEASE_WITH_GST_HOLD + Rule 37A tracker |
  | Invoice-number typo | 6% | 12 | RELEASE_FULL after verification |
  | Rounding gap ₹1–10 | 5% | 10 | RELEASE_FULL (within tolerance) |
  | Tax amount mismatch (2B lower) | 4% | 8 | RELEASE_WITH_GST_HOLD (the difference) + ESCALATE flag |
  | Duplicate invoice | 4% | 8 | BLOCK (second copy) |
  | Wrong GSTIN (bad checksum or another vendor's) | 4% | 8 | ESCALATE |
  | Split invoice / credit note | 4% | 8 | RELEASE_FULL if the verifier reconciles it, else ESCALATE |

- Also generated: **2B-only rows** (supplier uploaded an invoice we never booked). They appear in the exceptions list, because there is nothing to pay.
- Batch 3 has about 40% of each hard case as **unseen variants** (Part 0, #7).
- Tests: the same seed gives byte-identical output; every label is consistent (e.g. hold ≤ GST); case counts match the config; every generated GSTIN passes the checksum except the planted wrong ones.

### 4.3 `matcher`: deterministic matching
- Normalised keys: GSTIN, invoice number (upper-case, punctuation removed, leading zeros removed), date, taxable value, tax.
- Pass 1: exact match. Pass 2: match within the tolerances in `settings.yaml` (₹ gap, date ± days).
- Duplicate check: the same normalised key twice in the register.
- Tax split check: IGST vs CGST+SGST, using the place of supply and the GSTIN's state prefix.
- Anything left becomes `UNRESOLVED`, with the top-k candidate rows for the same GSTIN (or a near GSTIN).
- Tests: a table-driven test per case; property tests (a row is matched at most once; matching is the same whatever order the rows come in).

### 4.4 `agent`: LLM resolver (Claude Messages API, Python)
- **Changed in Phase 4:** the Messages API with a code-owned tool loop, not the Claude Agent SDK. The Agent SDK runs the Claude Code harness with built-in file, shell and web tools that would have to be switched off; with the Messages API the model is offered only the three tools below. Structured output via `output_config.format` with `ResolverProposal`'s schema (minus the keywords the API rejects); the reply is validated again with `ResolverProposal.model_validate`.
- **Read-only tools**, on an explicit allow-list enforced in code:
  - `get_candidate_rows(invoice_id)`
  - `get_filing_status(gstin, period)`
  - `get_vendor(vendor_id)`

  The model can only see rows for that invoice's scope, and it has **no tool that writes or pays**. "The agent can't move money" is then a fact about the code, not a promise in a prompt. Every tool call is logged.
- Model: `claude-haiku-5-5` by default (cheap for bulk). `claude-sonnet-5-5` is compared on batch 2 only if the Owner approves the spend. Cost per batch comes from the SDK result message.
- **Response cache:** sha256 of (model, prompt, schema, tool results) → reply, committed under `eval/llm_cache/`. The data is synthetic, so this is safe. A reviewer can then reproduce every number **without an API key and at no cost**. `--live` calls the model again.
- Tests: these use a fake provider (no network). They cover schema rejection, the tool allow-list, and the cache hit/miss path.

### 4.5 `verifier`: code re-checks every proposal (reason codes)

| Code | Check |
|---|---|
| `V_SCHEMA` | Output parses into `ResolverProposal` |
| `V_UNKNOWN_ROW` | Every proposed row id is one of the candidates this invoice was given |
| `V_ROW_USED` | No 2B row is matched twice in the batch (counting the matcher's matches) |
| `V_EVIDENCE` | **Every value the model quotes as evidence equals the real stored value.** This catches made-up evidence |
| `V_GSTIN_CHECKSUM` | Both GSTINs pass the checksum |
| `V_GSTIN_VENDOR` | The row's GSTIN belongs to this vendor |
| `V_TOTALS` | The matched rows' taxable value and tax add up to the invoice's (minus credit notes) within tolerance |
| `V_RATE` | tax ÷ taxable is a valid rate for the HSN codes on that date (`hsn_rates.csv`) |
| `V_SPLIT` | IGST vs CGST+SGST is consistent with the state codes |
| `V_CONFIDENCE` | confidence ≥ the threshold set on batch 2 |
| `V_NUMBER` | **Added in Phase 5.** A matched row has the invoice's number, or a likely typo of it (similar number, dated within 3 days, and not another booked invoice's exact number) |
| `V_FACTS` | **Added in Phase 5.** The facts behind the status are true (GSTR-3B filed for a release; no same-number or same-day lookalike row for "not in 2B"; booked before or paid in full for "duplicate"; an invalid or someone else's GSTIN for "wrong GSTIN") |

Any failure means the proposal is rejected and goes to exceptions with every failed code. Checks are pure functions. Tests: one passing and one failing case per code, plus Hypothesis property tests (random proposals never pass `V_UNKNOWN_ROW` / `V_ROW_USED` when they shouldn't).

### 4.6 `policy`: status → action, plus the bounds
- One table in `docs/policy.md`. Each row has: status → action → amount formula → legal basis → what the agent may not do.
- Legal basis (each line will be checked against the official text and cited with section/rule):
  - **Section 16(2)(aa):** ITC needs the invoice furnished by the supplier and communicated to the buyer (GSTR-2B).
  - **Section 16(2)(c):** the supplier has actually paid the tax.
  - **Rule 37A** (Notification 26/2022-CT): if the supplier hasn't filed GSTR-3B by 30 Sep after the financial year ends, the buyer reverses the ITC (with interest) and can re-claim it once the supplier files.
  - **Section 16(2), second proviso + Rule 37:** pay the supplier the value plus tax within 180 days, or reverse the ITC. This is where hold review-by dates come from.
  - **Withholding the tax portion** is a commercial practice that needs a term in the vendor contract. It is not a right given by GST law. `docs/policy.md` says so plainly.
- The bounds are in Part 5.

### 4.7 Audit log
- Reuses `db/audit.py`. Every invoice gets these events:
  - `matched`
  - `resolver_proposed` (prompt hash, model, cost, raw structured output)
  - `verified` (every check)
  - `decided` (action, amounts, legal basis)
  - `approved` / `rejected` (approver, time)
  - `payout_intent` / `payout_sent` / `payout_failed` / `payout_confirmed`
  - `kill_switch`
- `verify_chain` runs at the end of every batch and in the failure demo.
- **Added in Phase 7:** `batch_started` and `batch_finished` events bracket each batch, and a whole batch is written in one transaction ([docs/audit.md](docs/audit.md)).

### 4.8 Approval queue
- FastAPI routes:
  - `GET /batches/{id}/queue`
  - `POST /decisions/{id}/approve` and `POST /decisions/{id}/reject` (approver name required)
  - `POST /batches/{id}/kill`
- An approval approves the exact amount shown. If anything changes after the reviewer saw it, the approval is invalid. The review document is stored in the audit event, the same as v1.
- Test (bound B8): every other route and function is called, and none of them can create an approved instruction.
- **Added in Phase 8:** the approver sends back the review document's hash and the amount they saw; a mismatch is refused (409). Also `GET /audit/verify` and `GET /health`. BLOCK and ESCALATE items are queued as `no_payout` and can't be approved ([docs/approval.md](docs/approval.md)).

### 4.9 `payouts`: executor
- Interface `PayoutGateway`:
  - `create(instruction) -> Result`
  - `get(idempotency_key) -> Result | None`
- Implementations:
  - `SimulatedLedger`: SQLite with a UNIQUE idempotency key, plus a fault injector.
  - `RazorpayXGateway`: REST, test keys from `.env`, `X-Payout-Idempotency` header.
- The idempotency key is `sha256(batch_id | invoice_id | action | amount_paise)`. It is deterministic, so a retry after a crash produces the same key.
- **Corrected in Phase 9** (Razorpay's docs, 19 Dec 2026): RazorpayX keys are 4–36 characters, so the key is the hash's first 32 hex characters. There is no look-up by key, so the key is also sent as `reference_id` and `get` searches by it ([docs/payouts.md](docs/payouts.md)).
- **Write-ahead:** the `SUBMITTING` state and the audit event are committed *before* the API call. After a crash, the executor knows which calls may have gone out.
- States: `APPROVED → SUBMITTING → SENT → CONFIRMED`, or `→ FAILED_RETRYABLE → PENDING`. Bounds and the kill switch are re-checked right before each call.
- Past payouts are read through the **Razorpay MCP server** (test mode) to compute what is still outstanding. In simulation, they are read from the ledger through the same reader interface.

### 4.10 Failure demo (`invoiceguard demo-failure`)
1. The API is down from payout k onward. The rest are marked `PENDING`, and the audit shows where the run stopped.
2. The payout succeeds but the reply is lost. The retry with the same key returns the *same* payout, and the ledger has exactly one.
3. The kill switch is pressed mid-batch. Nothing after it is sent.

Test: a randomised crash point over 100 seeded runs → **zero double payments and zero overpayments**, and the audit chain verifies every time.

---

## Part 5. Hard bounds (each one has a test; code checks it in both policy and executor)

| # | Bound | Test idea |
|---|---|---|
| B1 | Never pay more than outstanding = total − Σ prior payouts on that invoice | Property test: random prior payouts; the sum paid never exceeds the total |
| B2 | A hold covers only GST (≤ cgst+sgst+igst). The taxable value is never held unless a human escalates | Every action amount satisfies hold ≤ tax and release ≥ taxable − (escalated hold) |
| B3 | Per-vendor release cap per batch | Hitting the cap turns the rest into ESCALATE |
| B4 | Per-batch release cap | The same, at batch level |
| B5 | Confidence below the threshold → ESCALATE, never RELEASE | Proposals just below the threshold are tested |
| B6 | Kill switch: no payout is sent after it is set | Set it between two payouts |
| B7 | One idempotency key → at most one payout | Duplicate submissions, lost-response replay |
| B8 | Only the human approval route can approve | Every route and function is called (v1's H5 test, reused) |
| B9 | BLOCK means ₹0 for that invoice in that batch | Duplicate case |
| B10 | A hold past its review-by date escalates | Clock-injected test |
| B11 | A release above ₹5 lakh needs two different people (added 22 Dec 2026) | One person can't finish it; the executor refuses it alone |

---

## Part 6. Evaluation harness (the main deliverable)

**Arms**, all run on the same batch 3 and written to one table in `eval/report.md`:
1. Rules only (strong baseline)
2. LLM only, no verifier (the model sees the invoice, the vendor's 2B rows, the filing status and the policy table, and outputs status + action)
3. **Rules + LLM, no verifier** (added: this isolates the verifier)
4. Rules + LLM + verifier (InvoiceGuard)
5. **Strong rules + LLM + verifier** (added 22 Dec 2026, Owner's call; rules below)

**Headline metrics (changed 12 Dec 2026, Owner's call).** Rules alone get 97.5% of statuses right on batches 1–2, so overall accuracy can't show what the model adds. The report leads with: (1) **human escalations saved** vs arm 1, and (2) **wrong payouts** (invoices proposed for release above the right amount; target zero). Accuracy follows.

**Metrics** (on the agent's *proposals*, before a human approves them):
- Match status: precision and recall per case type with Wilson 95% intervals; confusion matrix; seen vs unseen variants reported separately.
- Decisions: action accuracy (correct action and amount within ₹1).
- Money, in ₹:
  - ITC at risk found vs the true total.
  - **GST wrongly held:** Σ held where the correct action releases it.
  - **GST wrongly released:** Σ released that should have been held.
  - Duplicate payments prevented.
- Throughput: invoices per minute; share of invoices that reached the LLM; model cost per batch; p50/p95 latency.
- Exceptions: count, and the full list with reason codes.
- Calibration: accuracy per confidence band (Part 0, #11).

**Protocol** (pre-registered in this file before any batch-3 run, as in v1):
- Tune only on batches 1 and 2.
- Batch 3 is scored once at the final milestone, and the commit hash is recorded. A second look is allowed only after a bug fix, and both looks are reported.
- Every number comes from the run itself. Nothing is rounded up or left out, and failed hypotheses stay in.

**Hypotheses** (directional; pass or fail is reported):
- **E1.** Arm 4's recall on fuzzy cases (typo, split/credit note) is higher than arm 1's.
- **E2.** Arm 4's match precision is higher than arm 2's.
- **E3.** Arm 4's GST wrongly released is lower than arm 3's (this shows what the verifier adds).
- **E4.** Zero bound violations and zero double payments across every run and the 100-run failure test.

**Arm 5, registered 22 Dec 2026.** Written after seeing batch 1's results and before looking at any batch-2 result (the batch-2 run was in progress, its output unread).
- **Why:** on batch 1, arms 3 and 4 did worse than arm 1. They send the model every invoice the matcher leaves open (19), including 14 that arm 1's fallback rules already get right.
- **What it is:** arm 1 decides first. Only the invoices arm 1 still leaves UNRESOLVED go to the model, with the same prompt as arms 3 and 4, and every proposal goes through the verifier. It adds no model calls beyond arm 4's.
- **E5.** On batch 3, arm 5 sends fewer invoices to a person than arm 1 and releases no more money wrongly than arm 1.
- **Which arm is InvoiceGuard's default:** arm 5 if, on batch 2, it sends no more invoices to a person than arm 1 and over-releases ₹0. Otherwise arm 1 stays the better choice, and the write-up says so. This is settled before batch 3 is read.
- **Arms 1 to 4 and E1 to E4 stay as they are** and are reported whatever arm 5 does.
- **Known limit:** arm 5 was designed on batch 1, so its batch-1 score is not evidence. It also differs from arm 1 on only a handful of invoices per batch, so a small win proves little.

**One command:** `uv run invoiceguard reproduce`. It generates the data from the seed, runs all four arms from the LLM cache, writes `eval/report.md`, runs the failure demo and verifies the audit chain. No API key is needed.

---

## Part 7. Build order (one phase at a time: build → test → explain in plain words → Owner says go)

| Phase | Build | Done when |
|---|---|---|
| **0. Setup** ✅ | Tag `v1.0`; apply D1–D4; remove the OCR group (no code uses it any more) | The tests that remain pass; `uv sync` is light |
| **0. Owner** | Check the buildathon form; RazorpayX test account + test keys; try MCP `fetch_all_payouts` in test mode; set an Anthropic API budget | The answers are written into this plan |
| 1. `data_gen` ✅ | Generator + labels + the README mix table | Determinism and label tests pass |
| 2. `matcher` ✅ | Normalisation, tolerances, duplicate, tax split | Case tests and property tests pass |
| 3. `evaluation` ✅ | Arm 1 on batches 1 and 2 → draft `eval/report.md` | The report is written from code, with intervals |
| 4. `agent` ✅ | Resolver + read-only tools + cache; 10-invoice pilot to estimate cost **before** a full run | The pilot cost is reported to the Owner (live pilot on Groq's free tier, 12 Dec 2026: $0, 7 of 10 right, 3 escalated) |
| 5. `verifier` ✅ | All the V_ codes | One pass and one fail test per code, plus property tests |
| 6. `policy` ✅ | The action table, bounds B1–B5, B9, B10, `docs/policy.md` with citations | All bound tests pass |
| 7. Audit ✅ | New event types; concurrent-writer test | `verify_chain` is green after a batch |
| 8. Approval queue ✅ | API routes, kill switch, B8 test | API tests pass |
| 9. `payouts` ✅ | Gateway interface, simulated ledger, RazorpayX test gateway, B6/B7 | A test-mode payout succeeds (if access works) |
| 10. Failure demo ✅ | 3 scenarios + the 100-run randomised test | Zero double payments |
| 11. Final eval ✅ (settings frozen 22 Dec, scored 23 Dec 2026) | Freeze settings → one run on batch 3, all 4 arms | `eval/report_final.md` and the README headline come from it |
| 12. UI ✅ | Queue + report page (D1) | AppTest or Playwright smoke test |
| 13. Ship | `docs/architecture.md`, README top section, video script, mock panel | The Owner approves the push (push gate) |

**Threshold rule, written 19 Dec 2026 before any batch-2 model reply existed** (Part 0, #11). On batch 2, using arm 3's proposals (no verifier, so the model's own accuracy shows), `verifier.min_confidence` is the lowest of 0.5, 0.7 and 0.9 at which the proposals at or above it had the right status at least 90% of the time, counting all of them together. If fewer than 5 proposals sit at or above a value, that value can't be chosen. If no value qualifies, it is 0.9. The table and the choice are reported as they come out, and the value is then frozen with the other settings before batch 3 is read.

If time runs short, cut from the bottom: UI first, then the RazorpayX gateway (the simulated ledger stays), then the Sonnet comparison.

---

## Part 8. What makes this stand out (beyond the brief)

1. **The evidence check (`V_EVIDENCE`).** The model must quote the exact values it relied on, and code compares them with the stored data. That is "AI proposes, code verifies" in one function, and the panel can watch it reject a made-up quote live.
2. **The agent has no hands.** Its tools only read and are scoped to one invoice. Payouts exist only in the executor, behind human approval. Safety comes from structure, not from the prompt.
3. **The verifier's value is measured** (arm 3 vs arm 4), not just claimed.
4. **Holds have a legal clock** (the 180-day rule), which is a real-world catch most entries will miss.
5. **The lost-response failure.** This is what idempotency keys are actually for, and it shows you understand payments engineering, not just the API.
6. **Free, exact reproduction.** The committed LLM cache gives the same numbers on any machine, with no key.
7. **Stretch:**
   - A Rule 37A tracker by financial year.
   - Draft supplier nudges ("please file GSTR-1 for invoice X"): drafts only, never sent.
   - A cash cap from settlements.
   - InvoiceGuard exposed as an MCP tool.

**Competition note:** other public Track 4 repos already use "bounded" or "verified" framing, for example a payment-reconciliation agent and one that "abstains under ambiguity". This plan has not read their code. What sets this one apart is the **ITC → payout decision**, the **four-arm measured comparison**, and the **failure demo**.

---

## Part 9. Open decisions (the defaults apply if the Owner approves the plan unchanged)

| # | Decision | Default |
|---|---|---|
| D1 | UI: one Next.js page (brief) or a Streamlit page (v1, one language) | **Streamlit**: less to defend, AppTest already set up. Switch to Next.js if you want it as a frontend showcase |
| D2 | Remove the v1-only modules from `main` after tagging `v1.0` | **Yes** (Part 1) |
| D3 | Model and budget | `claude-haiku-5-5`; the Owner sets a ₹ cap; nothing runs live before the Phase 4 pilot estimate. **12 Dec 2026:** Groq's free tier (`openai/gpt-oss-20b`) is the default until there is Anthropic credit, with hard per-run limits |
| D4 | RazorpayX test payouts | Try in Phase 0. If unavailable, use the simulated ledger and say so in the README |

## Part 10. Risks

| Risk | Mitigation |
|---|---|
| Can't explain generated code in front of the panel | One phase at a time, a plain-language explanation after each one, and the Owner reads every file before the next phase |
| The numbers come out weak | Report them as they are. The exceptions list and failed hypotheses count in your favour |
| The GST law is misread | Every policy line cites a section or rule; an Owner check against the official text; the demo disclaimer |
| The LLM costs more than expected | Haiku by default, cost reported from the 10-invoice pilot, cache, Owner cap |
| The buildathon is closed | AI Builders form; the project stands as a portfolio piece and a paper |
| The audit chain forks under concurrent writes | A concurrent-writer test in Phase 7; serialise writes |

## Progress log

### Phase 0: setup (done, 12 Dec 2026)
**Done:**
- Tagged the last v1 commit (`bf75f4c`) as `v1.0`. The tag is local only until the Owner approves a push.
- Applied D2: removed from `main` the v1-only code (`extraction/`, `risk/`, `matching/`, `generator/`, `verdict.py`, `explain.py`, `analysis.py`, `review.py`, `store.py`, `api.py`, `ui.py`, `domain.py`, `db/load.py`, the v1 rules engine and v1 evaluations), their tests, the trained model, the sample PDFs and the v1 demo container.
- Moved v1's docs to `docs/v1/`.
- Dependencies: down to 7 runtime packages. The OCR/GPU group is gone, so `uv sync` no longer pulls multi-GB wheels. CI installs the default groups.
- Dropped the Groq provider (`LLM_PROVIDER` is now `ollama` or `claude`).
- `doctor` lost its GPU, Paddle and Tesseract checks. An unreachable Ollama is now a warning, since in v2 it is only the offline fallback.
- Added tests for `evaluation/stats.py`; its old tests were in the removed extraction tests. They check that it reproduces v1's published intervals.

**Result:** 60 tests pass, coverage 93%, ruff and mypy clean.

**Deviations from the plan:**
- **Migration 0002 moves to Phase 1.** An empty skeleton would be dead code; it will be written when the v2 tables exist. `db/models.py` still holds the v1 tables until then.
- **The OCR group was removed, not made opt-in,** because no code uses it now. It still exists at `v1.0`.

**D1 to D4:**
- D1: Streamlit, built in Phase 12.
- D2: done.
- D3: Haiku plus an Owner-set cap. Nothing runs live before the Phase 4 pilot.
- D4: try RazorpayX test payouts during the Owner's Week 0.

**Still on the Owner (Week 0):**
- Check the buildathon form still accepts responses.
- Get RazorpayX test keys and try `fetch_all_payouts` through the MCP server.
- Set an Anthropic API budget.
- Run `git pull` in the main checkout (local `main` is 19 commits behind GitHub).

### Phase 1: synthetic data (done, 12 Dec 2026)
**Built:**
- `domain.py`: shared records, with money as integer paise.
- `data_gen/`:
  - vendors and GSTINs;
  - invoice-number styles and typos;
  - one builder per planted case;
  - the batch generator;
  - CSV files;
  - right answers kept apart in `truth/`.
- `invoiceguard generate`.
- [docs/data.md](docs/data.md), and the mix table in the README.

**Measured:**
- Three batches of 200 invoices. Batch 3 holds 25 unseen-form invoices. GSTR-2B has 187–188 rows per batch.
- The same seed gives byte-identical files (tested).
- 99 tests pass, and the generator's files are 91–100% covered.

**Bugs the tests caught (both fixed):**
1. An invoice re-entered from an earlier month could belong to a vendor that was also a planted GSTR-3B non-filer this month. That gave it two problems at once. Re-entered duplicates now come only from vendors in good standing.
2. `doubled_digit` could double a leading zero (`0071` → `00071`). A simple rule undoes that, so the label "needs fuzzy matching" would have been wrong. `apply_typo` now enforces that only the two normalisable typos survive normalisation.

**Deviations from the plan:**
- **No migration 0002 yet.** The data lives in CSV files, and the matcher and evaluation read files, as in v1. The database tables (decisions, approvals, payout instructions, holds) arrive with the phases that write them (6–9).
- **Schemas are lean for now.** `Vendor` has no `fund_account_id` or cap yet (Phases 6 and 9). `PurchaseInvoice` has no `doc_type`, because the books hold invoices only and credit notes appear in 2B. `Gstr2bRow` has no `itc_available` flag, because no planted case uses it.
- **Missing from 2B and clean have one form only.** In batch 3, 40% of each of the other seven hard cases is unseen (25 invoices), not 40% of every case.

### Phase 2: deterministic matcher (done, 12 Dec 2026)
**Built:**
- `matcher/`: `match_batch` (pure), with a reason code on every result and candidate rows for each `UNRESOLVED` invoice. Details: [docs/matcher.md](docs/matcher.md).
- `normalise_invoice_number` and `InvoiceStatus` moved into `domain.py`, so the generator and the matcher share one definition of "a rule can undo this typo" and one status list.
- A `matcher:` section in `settings.yaml`: ₹10 amount tolerance, 3-day date tolerance, 5 candidates.
- `invoiceguard match --batch N`, which refuses the held-out batch unless `--final` is given.

**Measured (batches 1 and 2 only; batch 3 not run):**
- Decided by rules: 181 and 186 of 200. Wrong status or wrong 2B rows: 0 and 0. `UNRESOLVED`: 19 and 14.
- Every unresolved invoice that has true rows has all of them within the pinned row plus candidates (11 of 11, and 10 of 10).
- 142 tests pass; coverage 96% overall and 100% for `matcher/`; ruff and mypy are clean.

**Bug the tests caught (fixed):**
- The normaliser removed separators *before* stripping leading zeros, so `GT/26-27/007` kept its zeros (`27007`). It now strips zeros per digit run first. Batches 1–2 are byte-identical after the fix. In held-out batch 3, one invoice's easy typo changed form (`separator_or_case` became `leading_zero_dropped`), because that typo now counts as undoable. Case counts are unchanged.

**Decisions:**
- **No amount-only matching** when the numbers differ, and no subset-sum for splits. Both go to the resolver with candidates. This is the opposite of making rules-only look weak: what reaches the resolver needs judgement. Phase 3 settled it: "matcher alone" escalates `UNRESOLVED`, and arm 1 adds deterministic fallbacks (see Phase 3).
- **GSTR-3B is checked before a tax shortfall,** because then all the GST is at risk.

**Deviation from the plan:**
- Part 4.3 mentions candidates from "a near GSTIN". The matcher only uses the vendor's own GSTIN: no planted case needs more, and a wider search would hand the resolver rows from other suppliers.

### Phase 3: evaluation harness and rules-only baseline (done, 12 Dec 2026)
**Built:**
- `policy/actions.py`: the action table (status → action, GST held, release). Phase 6 adds the bounds, caps and citations on top.
- `evaluation/arms.py`: two model-free rows. "Matcher alone" escalates every `UNRESOLVED`. **Arm 1, rules only,** adds three deterministic fallbacks: a lone same-amount row is a typo; parts that add up are a split; no row and no same-amount row means not in 2B (hold the GST).
- `evaluation/score.py`: counts and paise sums, so batches add up exactly. `evaluation/report.py`: writes `eval/report.md` with Wilson intervals, a confusion matrix, money metrics and the exceptions list.
- `invoiceguard evaluate`, which refuses the held-out batch unless `--final` is given. [docs/evaluation.md](docs/evaluation.md).

**Measured (batches 1 and 2, 400 invoices; batch 3 not run):**
- Matcher alone: status right 367/400, fuzzy cases 19/40, 56 escalated, ₹0 over-released.
- Rules only: status right 400/400, action and amount right 400/400, fuzzy cases 40/40, 23 escalated (the 16 wrong-GSTIN and 7 credit-note invoices, whose right action is ESCALATE), ₹0 over-released, ₹0 GST wrongly held.
- 171 tests pass; coverage 97% overall and 96–100% for `evaluation/` and `policy/`; ruff and mypy are clean.

**What this means (say it plainly):**
- 400/400 is what tuning on these batches produces. It is not evidence of generalisation. Batch 3's unseen forms are the test.
- The typo fallback works because amounts are unique within a supplier in this data. There are no recurring same-amount invoices.
- With a perfect baseline on batches 1–2, the model arms can only show value on batch 3's unseen forms. That is the price of not rigging the baseline (Part 0 #6).

**Fixed while building:**
- The "not found" fallback first fired even when a same-amount row existed. That would hold the GST on an invoice that is probably in 2B. It now fires only when no open row has the same amounts. Otherwise the invoice is escalated. (No dev number changed; a test covers it.)

**Deviations from the plan:**
- **The action table arrived in Phase 3, not 6,** because action accuracy and the money metrics need it. Phase 6 still owns the bounds, caps, review-by dates and `docs/policy.md`.
- **An extra "matcher alone" row** is reported next to arm 1, so the value of the fallbacks is visible.
- **No throughput, cost or latency yet.** The report holds no timings, so it is byte-identical for the same inputs. These metrics arrive with the model arms, from the response cache.
- **"ITC at risk found"** is defined as the true ITC at risk on invoices given the right status.

### Data realism: contract vendors (done, 12 Dec 2026)
**Why:** rules-only scored 400/400 on batches 1–2, partly because every amount was unique within a supplier. Real books repeat amounts. The Owner chose to add this **before** Phase 4 and before batch 3 is ever scored.

**Built:**
- 3 vendors on a fixed-price contract (one HSN code and taxable value for the whole dataset). They get about 20% of invoices, spread over every case.
- 2 of each batch's 3 2B-only rows are an unbooked contract delivery at the same price.
- `vendors.csv` doesn't reveal contracts (tested).
- Closed a latent gap: a typo was checked only against numbers the vendor had issued *so far*. It is now also checked against the next 300 numbers. A new test checks that no booked number points at another row of its supplier. The old data had no such collision.
- The rules-only typo fallback now needs the **same date** (`typo_max_date_gap_days: 0`), tuned on batches 1–2.

**Measured (batches 1 and 2; batch 3 not run):**
- Matcher: still 0 wrong decisions and 0 wrong rows. `UNRESOLVED`: 19 and 18. True rows are reachable for all unresolved invoices that have them (12 of 12, 8 of 8).
- Rules only, first try (3-day date window): 390/400, with one missing invoice wrongly matched to a contract delivery 2 days away. That over-released ₹8,833.84 of GST.
- Rules only, same-date rule: **390/400, ₹0 over-released, ₹0 GST wrongly held.** All 10 misses are missing-from-2B invoices escalated to a person (₹506,329.93 parked).
- Matcher alone: 363/400.
- 179 tests pass; ruff and mypy are clean.

**Also found:** the Phase 2 test "normalising twice changes nothing" was false for the fixed normaliser (`0-5` → `05` → `5`). The matcher normalises raw numbers once, on both sides, so no decision is affected. The test now checks properties that hold (case and the kind of separator never matter; the key is letters and digits only) and documents the edge case. Hypothesis also rejected a first replacement that claimed deleting separators never matters: they mark where a digit run ends.

**Numbers above this entry** (Phases 1–3) describe the dataset before contract vendors and are kept as history. The current numbers are in [docs/matcher.md](docs/matcher.md), [docs/evaluation.md](docs/evaluation.md) and [eval/report.md](eval/report.md).

### Phase 4: LLM resolver (done, 12 Dec 2026; live pilot on Groq's free tier)
**Built:**
- `agent/proposal.py`: the `ResolverProposal` schema (enums, ids, numbers and quoted values only) and its mapping to the policy's statuses.
- `agent/tools.py`: three read-only tools scoped to one invoice. Unknown tool names and out-of-scope ids, GSTINs, periods or vendors are refused and logged.
- `agent/resolver.py`: the tool loop (at most 6 replies), validation of the final JSON, and rejection (escalate) for bad JSON, another invoice's id, a refusal, a cut-off reply or too many turns.
- `agent/cache.py`: sha256-keyed reply cache under `eval/llm_cache/`. Replay is the default and never calls the API; `--live` fills misses.
- `agent/backend.py`: the Messages API adapter (`anthropic` SDK 2.20.0) with structured output and effort; tests use a scripted fake.
- `evaluation/model_arms.py`: **arm 2** (LLM only: every invoice, every 2B row of the supplier) and **arm 3** (rules + LLM: the matcher's `UNRESOLVED` invoices and its candidate rows). The report gains model use and cost, and calibration by confidence band.
- `invoiceguard pilot`: a pre-spend cost guess with its assumptions printed; `--live` runs the measured 10-invoice pilot. [docs/resolver.md](docs/resolver.md).

**Measured:**
- Pre-spend guess, Claude Haiku 5.5, no API call: pilot about $0.0124; arm 3 about $0.0232 (batch 1) and $0.0220 (batch 2); arm 2 about $0.2535 and $0.2551. These are guesses from character counts, not measurements.
- No live call has been made, so arms 2 and 3 have no saved replies. `eval/report.md` lists them as not run.
- 216 tests pass; coverage 97% overall and 98–100% for `agent/` (the real API adapter is tested with a stub client, not the network); ruff and mypy are clean.

**Deviations from the plan:**
- **Messages API instead of the Claude Agent SDK** (Part 4.4 says why).
- **Arm 3's "rules" are the matcher,** not the rules-only fallbacks, so arm 3 is exactly InvoiceGuard without the verifier.
- **Three more proposal statuses** (`SUPPLIER_3B_NOT_FILED`, `DUPLICATE`, and `MATCHED` in place of `MATCHED_FUZZY`) so arm 2 can cover every case.
- **`--live` fills cache misses** rather than re-asking for everything. To re-ask, delete the saved replies first.
- **No throughput or latency yet:** a replay takes no model time, so they need live runs.

**Live pilot, first try (12 Dec 2026, Owner approved):** the sign-in worked, but the API refused the first request: the Anthropic account has no credit balance (HTTP 400). **Nothing was spent and no reply was saved.** The commands now print one clear line for API errors (exit code 3) instead of a traceback.

**Still open (optional):** a Claude pilot needs credit on the Anthropic account and a spend limit (guessed at about $0.0124 on Claude Haiku 5.5). Groq covers the pilot in the meantime.

**Groq as a free provider (12 Dec 2026, Owner asked):** with no Anthropic credit, the Owner asked for the free Groq tier "with limits and restrictions" so people can trust it.
- `agent/groq_backend.py` (`groq` SDK 1.7.0): `openai/gpt-oss-20b` by default; tools on one call, then a strict JSON-schema call for the answer (Groq can't do both at once); temperature 0, seed 2026, 5 retries on a 429.
- `agent/limits.py`: per run, a request, token and dollar limit checked **before** each call, and pacing to requests and tokens a minute. Groq: 900 requests, 180,000 tokens, $0.00, 25 a minute, 7,000 tokens a minute (just under the free tier's 1,000 / 200,000 a day and 30 / 8,000 a minute). Claude: 1,000 requests, 3,000,000 tokens, $1.00, 50 a minute.
- `settings.yaml`: `resolver.provider` (default `groq`) and per-provider `allowed_models` and limits; every allowed model must be priced. `--provider` on `pilot` and `evaluate`; `doctor` warns when the key is missing.
- Both backends now build their own messages from their own record of the conversation, so the cache keys did not change.
- Guess, no API call: Groq pilot about 92,787 tokens; arm 3 batch 1 about 169,290 tokens (fits one run); arm 2 batch 1 about 1,975,504 tokens (too big for one free day). $0.
**Live Groq pilot (12 Dec 2026, free tier, `openai/gpt-oss-20b`, Owner's key):** 10 invoices, measured: about 18,000 tokens over the final run's 9 live calls (earlier attempts saved 5 replies that replayed for free), $0, 60 s waiting on rate limits.

| Invoice | Truth | Model | |
|---|---|---|---|
| b1-i0004 tax mismatch | TAX_MISMATCH | TAX_MISMATCH | right |
| b1-i0007 missing from 2B | NOT_IN_2B | NOT_IN_2B | right |
| b1-i0005, b1-i0006 clean | MATCHED | MATCHED | right |
| b1-i0034, b1-i0039, b1-i0072 number typos | MATCHED | MATCHED | right |
| b1-i0003 missing from 2B | NOT_IN_2B | CANNOT_DECIDE | escalated |
| b1-i0001, b1-i0002 clean | MATCHED | malformed tool call | escalated |

Status right on 7 of 10; the other 3 went to a person; none was wrong with a confident answer. Only statuses are compared here; the rows the model named are checked by the verifier (Phase 5) and the full evaluation. Ten invoices is far too few for a rate: this shows the loop works, not how good the model is.

**Two failures found live, both now escalate instead of stopping the run:** Groq rejects a reply itself when the model writes a tool name with chat-format tokens glued on (`get_vendor<|channel|>commentary`, code `tool_use_failed`) or a final answer that breaks the schema (an evidence field `CGST`, code `json_validate_failed`). The first becomes the stop reason `bad_tool_call`; the second goes through our own validation. Any other API error still stops the run with one line.


### Phase 5: verifier (done, 12 Dec 2026)
**Built:**
- `verifier/checks.py`: 12 checks, each a pure function; `verify` runs the ones that apply to the proposed status and reports every failure. A failure escalates the invoice with the failed codes. [docs/verifier.md](docs/verifier.md).
- **Arm 4** (`rules_llm_verified`): arm 3's replies, each checked first. No extra model calls.
- **Report headline** (Owner's call): escalations saved vs rules only, and wrong payouts, above accuracy. A verifier section lists failures by code.
- `pilot` prints the verifier's verdict for each reply; `pilot --replay` re-runs it from saved replies (free, no key).
- `settings.yaml` `verifier:`: `min_confidence: 0.7` (**provisional**: to be set from batch 2's calibration table once batch 2 has saved replies) and `lookalike_min_similarity: 0.6` (the baseline's typo value).

**Measured:**
- Live Groq pilot replies, replayed: the 7 proposals passed (they were the 7 right answers); the 2 broken replies failed `V_SCHEMA`; the `CANNOT_DECIDE` went to a person.
- Batches 1–2, every invoice: the right answer as a proposal passes **400 of 400**; a wrong status (with no rows and with the true rows) passes **0 of 5,018**; a wrong row with the right status passes **9 of 2,268** (worst case: the wrong row treated as free). The 9 are lookalikes code can't tell from a typo (unbooked contract deliveries, or the row of an invoice booked with a typo); status and money are still right.
- A fake "reckless" model (everything `MATCHED` at 0.99): arm 3 makes wrong payouts, arm 4 makes none.
- 274 tests pass; coverage 97% overall, 96% for `verifier/checks.py`; ruff and mypy are clean.

**Found while testing (all on batches 1–2):**
- Contract vendors' same-amount rows passed every amount check as the wrong invoice's row (752 of 2,268). Fixed with `V_NUMBER`, in two steps: similar number and close date (133 left), then "not another booked invoice's exact number" (9 left).
- The first "not in 2B" lookalike rule refused 10 right answers (other contract deliveries share the amount). Fixed by counting only unclaimed rows with a similar number on the same day.
- A made-up row id passed `V_UNKNOWN_ROW` when the caller listed it as shown; rows are now checked against the batch.

**Deviations from the plan:**
- Two extra checks, `V_NUMBER` and `V_FACTS` (Part 4.5).
- `min_confidence` is provisional, not yet set on batch 2 (no batch-2 replies yet).
- Arms 2–4 are still not run on a full batch: only the 10 pilot replies are saved. A full arm-3/4 run on batch 1 needs about 169K tokens (one free Groq day); batch 3 is still untouched.

### Phase 6: policy and hard bounds (done, 12 Dec 2026)
**Built:**
- `policy/bounds.py`: `apply_bounds` escalates any decision that would break B3 (vendor cap), B4 (batch cap), B5 (low model confidence) or B10 (hold past its review-by date), and gives every hold a review-by date. `violations` re-derives all seven bounds (B1–B5, B9, B10) from the invoices alone; the executor will run it again in Phase 9.
- `policy/actions.py`: each status carries its legal basis; a hold is now capped at what is still owed (B1).
- `settings.yaml` `policy:`: vendor cap ₹20 lakh and batch cap ₹1.5 crore per batch (the Owner's to change), hold review at invoice date + 150 days.
- Evaluation applies the same bounds to every arm and reports bound violations in the headline, plus a bounds table.
- [docs/policy.md](docs/policy.md): the table, the bounds, and each citation with how it was checked.

**Measured:**
- Batches 1–2: **0 bound violations** in every arm that ran; no bound escalated anything; rules only is unchanged (390 of 400, 35 to a person). The caps sit above the real totals (largest vendor ₹17.6 lakh, largest batch ₹1.29 crore of correct releases).
- 291 tests pass; `policy/` coverage 100%; ruff and mypy are clean.

**Citations checked (12 Dec 2026):** s.16(2)(c) and the 180-day second proviso against CBIC's consolidated CGST Act (as on 31.08.2021); r.37A and the r.37 amendment against Notification 26/2022-Central Tax. **s.16(2)(aa) is still unverified** (secondary sources only); it is item L1 in the GST checklist. CBIC's HTML law pages failed with a certificate error, so the official PDFs were read instead.

**Found while testing:** a hold could exceed what was still owed if earlier payments covered more than the taxable value. Impossible in the synthetic data (advances are at most 50% of the taxable value), fixed anyway.

**Deviations from the plan:**
- B5 applies to every model arm (2–4), not only arm 4, so arms compare fairly.
- The caps are defaults, not Owner-set values.

### Phase 7: audit log (done, 19 Dec 2026)
**Built:**
- `db/events.py`: 13 event types, each with a fixed actor (human for approve, reject and kill switch; agent for the model's proposal; system otherwise) and a schema that refuses unknown or missing fields. Approval, payout and kill-switch events are defined now and written from Phases 8–9. `invoice_history` rebuilds one invoice's trail.
- `db/audit.py`: `write_atomically` runs a write in one transaction; a writer that lost the race to the end of the chain is rolled back and retried after a short random wait. Any other error is raised at once.
- The resolver now keeps the model name, the prompt hash and the raw reply, so `resolver_proposed` can record them. Model arms return one step per model call.
- `pipeline.py` and `invoiceguard run --batch N`: match, decide, bound, write the whole batch's events in one transaction, then verify the chain. Model arms only replay saved replies; nothing is approved or paid.
- [docs/audit.md](docs/audit.md).

**Measured:**
- Batch 1, rules only: 200 decided (146 release in full, 29 release with GST held, 8 block, 17 escalate), 0 bound violations, 402 events, chain verified. Batch 2 appended to the same log: 804 events, verified.
- 8 threads × 25 writes at once: 200 events on one unbroken chain, none lost or doubled.
- 313 tests pass; `db/events.py` and `pipeline.py` coverage 100%; ruff clean; mypy clean on `src`.

**Found while testing:** on SQLite the file lock stops a second writer before the unique `prev_hash` check is reached, so the test for the unique guard writes a stale row directly. The guard is still what keeps the chain whole on a database without a file lock.

**Deviations from the plan:**
- Added `batch_started` and `batch_finished` events (not in 4.7) so a reader can see where each batch begins and ends, and the batch's bound re-check is on record.
- `run` replays saved replies only; the default arm 4 stops with "not run" until a full batch of replies is saved (only the pilot's 10 exist).

### Phase 8: approval queue (done, 19 Dec 2026)
**Built:**
- Migration 0002 and three tables: `approval_queue` (each decision with its review document and the document's hash), `approved_instructions` (what Phase 9 pays), `kill_switches`.
- `approval/queue.py`: the pipeline queues every decision in the same transaction as its audit events. `approve` needs a named person, the hash and the amount they were shown, a pending item and no kill switch; it writes an `approved` event holding the review document. `reject` needs a reason. The kill switch stops approvals and writes one `kill_switch` event.
- `api.py` (FastAPI, `uv run fastapi dev`): `GET /batches/{id}/queue`, `POST /decisions/{id}/approve`, `POST /decisions/{id}/reject`, `POST /batches/{id}/kill`, `GET /audit/verify`, `GET /health`.
- [docs/approval.md](docs/approval.md).

**Measured:**
- Batch 1, rules only: 200 queued, 175 pending (146 release in full, 29 release with GST held), 25 no payout.
- B8: calling every other route, every other queue function and the pipeline creates 0 approved instructions; the approval route creates exactly 1. Statically, instructions are built in one file and approved from one.
- 330 tests pass; `approval/` and `api.py` coverage 100%; ruff clean; mypy clean on `src`.

**Found while testing:** the first static B8 check also matched the class definition in `models.py`; it now matches only places that build an instruction. A test that edits a stored review document directly in the database showed the queue must re-hash the document on approval, not only compare the stored hash; it does.

**Deviations from the plan:**
- Rejections need the hash too (a person rejects what they saw) and are still allowed after the kill switch, because they move no money.
- No login and one approver per payout, as in v1. Sign-in was built later (Phase 14); an OTP step was not.

### Phase 9: payouts (done, 19 Dec 2026)
**Built:**
- `payouts/gateway.py`: the `PayoutGateway` interface (`create`, `get`), the idempotency key, and two error kinds: `GatewayUnavailable` (may have paid; retry with the same key) and `GatewayRejected` (nothing paid).
- `payouts/ledger.py`: `SimulatedLedger`, with a unique key, RazorpayX's same-key rules and a fault injector (down from call *k*; pay, then lose the reply).
- `payouts/executor.py`: re-checks the kill switch, the approved document and amount, and every money bound right before each payout; commits SUBMITTING and `payout_intent` before the call; resumes by looking the key up first; confirms by status.
- `payouts/razorpayx.py`: RazorpayX test mode (`POST /v1/payouts`, `X-Payout-Idempotency`, look-up by `reference_id`); live keys refused. Migration 0003 (`payouts`, `sim_ledger`); `payout_refused` event; `invoiceguard pay`.
- [docs/payouts.md](docs/payouts.md).

**Measured:**
- Batch 1 by hand: 175 approved; reply to payout 50 lost; run 1 stopped (49 sent, 1 retryable, 125 pending); run 2 recovered payout 50 by its key and paid the rest: 175 confirmed, 175 ledger payouts, ₹1,11,98,514.51 paid = the approved total; chain verified (1,103 events).
- 360 tests pass; `payouts/` coverage 98% (the rest is defensive guards and a cross-batch case); ruff clean; mypy clean on `src`.

**Found while testing:** Razorpay's 4–36 character key limit (above). A `SecretStr("")` counts as set, so empty RazorpayX keys in `.env` would have passed the "configured" check; empty now counts as missing.

**Deviations from the plan:**
- **RazorpayX not tried live** (no test keys); the phase's "done when" (a test-mode payout succeeds) waits on the Owner's keys. The simulated ledger stands in, as the plan allows.
- **Past payouts come from the batch files and the executor's own records, not the Razorpay MCP server** (also needs test keys).
- Added REFUSED and FAILED to the states, so a bound failing at pay time and a refused request are on record apart from retryable failures.

### Phase 10: failure demo (done, 19 Dec 2026)
**Built:**
- `payouts/demo.py` and `invoiceguard demo-failure`: approves 20 payouts of batch 1 through the approval route (so B8 holds), in throwaway databases, then runs the three scenarios and 100 seeded runs that fail one to three times at random (API down, lost reply, crash before a call, crash after a payout, kill switch) before running clean. After every attempt: no double payment, no overpayment, chain verified. Writes [eval/failure_demo.md](eval/failure_demo.md).
- Payout details in [docs/payouts.md](docs/payouts.md).

**Measured:**
- Scenario 1: down from call 6 → 5 sent, 1 retryable, 14 pending; the audit log ends with the intent and the failure for b1-i0008; next run: 20 confirmed. Scenario 2: payout 4's reply lost → found by its key next run; 1 ledger payout for that invoice; 20 confirmed. Scenario 3: kill after payout 5 → 5 sent, 15 pending; a later run makes 0 gateway calls.
- 100 seeded runs, 131 failures fired (26 down, 28 lost reply, 32 crash before call, 21 crash after pay, 24 kill): **0 double payments, 0 overpayments, chain verified after every attempt**; 76 runs fully confirmed, 24 stopped by the kill switch; at most 4 attempts.
- 367 tests pass (the 100-run test takes about 40 s); ruff clean; mypy clean on `src`.

**Found while testing:**
- The fault injector marked a kill planned for a look-up call as fired without doing anything, which would have overstated what was tested. Faults now fire only on calls where they can happen, and the report counts only faults that fired.
- At first, faults were drawn from call numbers the run often never reached; they are now drawn from reachable calls (payout calls for crashes and the kill switch, look-ups too for outages and lost replies).
- A test assertion of mine was wrong (call numbers restart each attempt); the property it meant, nothing paid after a kill, was already checked after every attempt.

**Deviations from the plan:**
- Crashes are simulated inside the process (an exception nothing catches), not by killing the OS process, so the demo databases skip fsync to keep 100 runs fast (about 30 s).
- The demo approves on behalf of the person running it, through the real approval route, in demo databases only.

### Phase 11: final evaluation (in progress)
**Built:** `evaluate --arms` runs chosen model arms only, because arm 2 needs about 2M tokens a batch and the free tier allows 200K a day.

**Batch 1, live on Groq's free tier (`openai/gpt-oss-20b`), finished 22 Dec 2026.** The first attempt (19 Dec) stopped on a dropped connection; the second resumed from the saved replies. 19 of 200 invoices went to the model: 59 replies, 88,057 tokens in and 40,037 out, $0.

| Arm | Status right | Sent to a person | Over-released |
|---|---|---|---|
| Rules only | 195/200 | 17 | ₹0 |
| Rules + LLM | 192/200 | 18 | ₹0 |
| Rules + LLM + verifier | 188/200 | 24 | ₹0 |
| Arm 5: strong rules + LLM + verifier | 197/200 | 15 | ₹0 |

**The LLM arms did worse than the rules on this batch.** Arms 3 and 4 send the model all 19 invoices the matcher leaves open, including the 14 that the rules-only fallbacks already settle correctly. The verifier sent 11 of 19 proposals to a person. This is a development batch and one small model, so it is not the final result.

**Arm 5** (registered in Part 6) sent 5 invoices to the model: 2 right, 3 to a person, no new API calls. It was designed on this batch, so 197 is not evidence that it works. Arms 3 and 4 score exactly the same as before the code was reworked to add it. `invoiceguard run` still defaults to arm 4 until batch 2 settles the choice.

**Batch 2, live, 22 Dec 2026:** stopped by Groq's daily limit with 17 of its 18 model invoices answered. The API allows this account 100 requests a day, not the 1,000 in Groq's docs, so the per-run limit is now 90. The replies are saved. No batch-2 score has been read yet.

**Batch 2 finished and settings frozen, 22 Dec 2026.** 18 of 200 invoices went to the model: 52 replies, 72,074 tokens in and 32,779 out, $0. First read at the provisional 0.7 limit:

| Arm | Status right | Sent to a person | Over-released |
|---|---|---|---|
| Rules only | 195/200 | 18 | ₹0 |
| Rules + LLM | 190/200 | 22 | ₹0 |
| Rules + LLM + verifier | 188/200 | 25 | ₹0 |
| Arm 5 | 197/200 | 16 | ₹0 |

**Threshold rule applied** (arm 3's proposals; 7 more replies were rejected and carry no confidence):

| Confidence at or above | Right | Meets 90%? |
|---|---|---|
| 0.5 | 8 of 9 (88.9%) | No |
| 0.7 | 8 of 9 (88.9%) | No |
| 0.9 | 7 of 7 (100%) | **Yes: chosen** |

**Default-arm rule applied:** arm 5 sends no more to a person than arm 1 and over-releases ₹0, so it is the default. It passes at 0.7 (16 against 18) and at the frozen 0.9 (17 against 18). At 0.9 it gets 196/200 right on both batches, against 195 for rules alone. That is one invoice per batch: too few to prove much.

**Batch 3 run:** same arms, one run, from the frozen commit. The free tier gives back one request every 14 minutes, so replies are collected over about a day; no score is looked at until every selected arm has finished. Arm 2 needs about 2M tokens and is reported as not run.

**Batch 3 result (first and only look, 23 Dec 2026):** rules only 198/200 right, 13 to a person, ₹0 over-released. Arm 3: 192, 18, ₹8,833.84. Arm 4: 189, 21, ₹8,833.84. Arm 5: 198, 12, ₹8,833.84. **E1, E3 and E5 failed, E4 held, E2 was not tested.** The one wrong release is a look-alike bill from a supplier with one fixed price; the verifier had no check for it. Details: [docs/evaluation.md](docs/evaluation.md).

**After batch 3 (23 Dec 2026):** both known gaps fixed, tests first: the verifier wants the same date for a typo, and a credit note goes to a person before any release. Second look at batch 3, from the same saved replies: arm 5 198, 13, ₹0; arm 4 188, 23, ₹0; rules only unchanged. Batches 1 and 2 unchanged. Wrong rows passing the verifier: 0 of 2,268, was 9. The first score stays the headline. **Still the Owner's call:** whether rules alone should be the default.

### Phase 12: review screen (done, 22 Dec 2026)
**Built:** `ui/` (plain HTML, CSS and JavaScript served by the API), and three read-only routes: batches, payouts, and one invoice's history. Details in [docs/approval.md](docs/approval.md).

**Checked in a browser** on batch 1 decided by arm 5, in a throwaway database: approving without a name is refused; three quick clicks approve one invoice; a decision made elsewhere is refused with the reason; reject needs a reason; a paid payout shows as confirmed; stopping the batch disables approval; no sideways scrolling at 375 px.

**Deviations from the plan:**
- **Not Streamlit (D1).** Approvals must go through the API route (B8), so Streamlit would have meant a second server and a new dependency.
- The report page is not built; `eval/report.md` stays the report.
- No automated browser test ("done when" asked for one). The browser checks were done by hand.

### Phase 12b: the web app rebuilt, two-person approval, new name (done, 22 Dec 2026)
The Owner found the first screen unimpressive and asked for a comparison with Razorpay and others, any worthwhile additions, and a better name.

**Built:** four pages (overview, payments, suppliers, activity), three read-only routes, bound B11, and [docs/comparison.md](docs/comparison.md).

**Corrected by the research:** holding only the GST is not new. ClearTax does it, and RazorpayX checks supplier filings. What the pages I read don't show is proof beside each payment.

**Name:** PakkaPay, on the app and README. The package and commands stay `invoiceguard`: the batch-2 run is using them, and renaming code before the final run adds risk for no gain. A web search found no payments company with this name; that is not a trademark check.

**Checked in a browser** on batch 1, arm 5, in a throwaway database: all 200 payments open without an error; one-person and two-person approval, reject, search and filters; no sideways scrolling at 390 px. This found and fixed a crash on the invoice where the AI was unsure. Still no automated browser test.

### Phase 14: from demo to product (done, 22 Dec 2026)
The Owner asked to close the gaps behind a self-review of 7.5/10 (student project) and 4/10 (usable product). Not in the first plan.

**Built:**
- `auth.py`: accounts, roles and sessions. The approver's name now comes from the session, so B11 is a real control. Migration 0006.
- `followup.py`: held GST is checked again a month later, as a new batch (101) through the unchanged pipeline. The frozen batches 1 to 3 are not touched, and no evaluation code changed.
- `invoiceguard demo`, a Dockerfile, and a private database copy per visitor.
- `tests/test_browser.py`: a real browser clicks through approving, two people, a viewer, the follow-up and stopping. Closes the Phase 12 gap.
- [docs/architecture.md](docs/architecture.md) and [docs/video_script.md](docs/video_script.md) (Phase 13).
- Narrated video (22 Dec 2026): [video/README.md](video/README.md). Remade on 23 Dec after a review called it slow, long and too excited: 3D scenes, music, and the final test's result including its one mistake. That 75-second cut was too fast for a pitch, so the film is now 2 min 53 s: slower speech, soft music without drums, and added scenes on how a bill is checked, what the AI cannot do, one key per payment, what went wrong and its fix, and what is not done yet.

**Found while building:** counting our own earlier payouts both as prior payouts and as executor records would have refused every follow-up payment. They are now matched by key and counted once, and a returned first payment stops the GST. The browser tests then caught a stop button that did nothing while a batch was loading, and a page check caught a stray "false" on ordinary payments. Both are fixed and tested.

**Not built, on purpose:** PDF reading, real GSTR-2B access, a second sign-in factor. **Not possible here:** RazorpayX live (needs the Owner's test keys).

### Phase 15: a business's own files (done, 22 Dec 2026)
The Owner asked to fix the weak points that code can fix. "Only made-up data" was the largest. No setting, prompt, matcher, verifier, policy or evaluation code changed, so the frozen final test is not affected.

**Built:**
- `books/`, `invoiceguard check-books` and `open-books`: a purchase list (CSV) and the portal's GSTR-2B JSON become a batch for the unchanged pipeline, rules only. Records must sit in `data/private/`.
- It asks a person for the two things GSTR-2B doesn't say (GSTR-3B filing, and which invoice a credit note reduces), and sets aside what the rules can't judge, with the reason.
- `pay` and `follow-up` refuse real records, because one simulates the bank and the other makes up a GSTR-2B.
- [docs/own_books.md](docs/own_books.md), [docs/interview_guide.md](docs/interview_guide.md), an example in `examples/own_books/`.

**Checked:** batch 1 written out as portal JSON and CSV and read back gives the same decisions, except for GSTINs that only a separate supplier list could show to be wrong; none of those is paid in full.

**Not checked:** a real file from the portal. The field names come from two public sources, not from GSTN.

**Found while building:** a purchase list without HSN codes could not be read back after saving (fixed). `follow-up`, and the new command, would crash on the rupee sign when Windows sent the output to a file (fixed). **The frozen matcher has a gap:** it checks GSTR-3B before credit notes, so an invoice with both problems gets its goods value released in full. It is recorded in [docs/matcher.md](docs/matcher.md) and as an expected failure in `tests/test_matcher.py`, fixed on 23 Dec, after batch 3 was scored.

### Payout review: six fixes and webhooks (done, 22 Dec 2026)
Not a planned phase. The Owner asked for a review of the work as Razorpay would read it.

**Found and fixed:** six defects in the payout code, each proven by a failing test first. They are listed in [docs/payouts.md](docs/payouts.md). The 100-crash demo had missed them because it never injected a *wrong* answer from the gateway.

**Built:**
- `payouts/states.py`: one function decides what a gateway answer means. New states: REVERSED (money came back, even after CONFIRMED) and NEEDS_REVIEW (money may have moved unexpectedly; still counts against B1).
- `payouts/webhook.py`, `POST /webhooks/razorpayx`, migration 0004: signed, de-duplicated RazorpayX webhooks.
- README: new top section; v1's results moved to [docs/v1/RESULTS.md](docs/v1/RESULTS.md).

**Changed on purpose:** two old tests expected FAILED for a wrong amount and for a reversal. They had the wrong expectation written down, so they now expect NEEDS_REVIEW and REVERSED.

**Gaps the review found but did not fix:** no review screen (built later the same day, Phase 12); the approver's name is typed, not proven by a login; no route to re-approve a reversed payout; RazorpayX untried live.

**Buildathon check (22 Dec 2026):** the 5 September cohort is closed. The official form says it was reopened for future cohorts and AI Builder Intern roles. The page asks for a public repo, a 5-minute pitch video and the architecture; the Track 4 bar is at least 50 synthetic records, a measured match rate and an honest exception list.

## Working rules (carried over from v1)
- No push, submission or spending without the Owner's explicit go-ahead. Before any push: a secret scan, the disclaimer, the diff shown, then a clear yes.
- Keep PLAN, README and docs in step with the code in the same change.
- Synthetic data only. `data/private/` and `data/photos/` are never committed (already in `.gitignore`).
