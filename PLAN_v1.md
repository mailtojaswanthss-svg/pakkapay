# InvoiceGuard: Plan, version 1 (closed)

> **Superseded on 12 Dec 2026 by [PLAN.md](PLAN.md)** (the verified payables agent). This file is kept unchanged as the record of version 1: its pre-registered evaluation protocol, build order and progress log. Version 1 is complete; the Owner items in its progress log carry over to the new plan.

Status: **closed; weeks 1-4 done, weeks 5-6 partly (see the progress log).** Revised 1 Nov 2026 after the EGM review ([egm-review/consolidated_review_report.md](egm-review/consolidated_review_report.md)). Based on [RESEARCH.md](RESEARCH.md). Roles: **Owner** = the project author (approves pushes, spending and GST verification); the coding assistant writes code and docs.

Numbers about the dataset live in [docs/v1/data.md](docs/v1/data.md) and measured results live in [docs/v1/results/](docs/v1/results/). This plan points to them instead of copying them.

> Not tax or legal advice. Not affiliated with any company or government body. All *published* data is synthetic; a small private real-invoice set is used locally and reported only as totals (Part F).

---

## Part 0. Problem, goals, non-goals, limits

**Problem.** Small Indian businesses and their accounts staff pay supplier invoices that are wrong in ways the GST rules can detect: invalid GSTINs, the wrong tax split, wrong rates, totals that don't add up, duplicates, and invoices that don't match the PO or the payment. These mistakes usually surface only at return time (GSTR-2B matching, input tax credit), after the money has gone. Checking **before payment** is cheaper. See RESEARCH.md §1 and §4.

**Goals** (each has a measure in Part G):
1. Extract invoice fields from PDFs and images, with a confidence per field (G1).
2. Detect hard errors with exact rules at the precision and recall targets in G4.
3. Match each invoice to its PO and bank payment (G2, matching row).
4. Add a calibrated risk score that helps on patterns rules can't see (H2).
5. Explain every finding with a citation to the GST text it relies on.
6. A human always makes the decision, and every step is audit-logged.

**Non-goals:** live GSTN or IRP lookups, real GSTR-2B, Tally or ERP integration, multi-page invoices, reverse charge, bills of supply, SEZ, exports and imports, credit and debit notes, e-invoice IRN or QR checks, multiple users, and production scale.

**Limits and trust assumptions:**
- Single user on a single machine.
- Anyone with write access to the SQLite file is trusted. The hash chain detects accidental or casual edits; it is **not** tamper-proof against someone who can also rewrite it.
- One large model loaded on the 8 GB GPU at a time. The pipeline batches by stage, and reported latency includes model swaps.
- Rates use the **invoice date** as a simplification. Time of supply (CGST Act s.14) can differ; this goes to the CA (FIELDWORK_GUIDE Q10).
- A GSTIN whose 14th character isn't `Z` is treated as invalid. That holds for regular B2B taxpayers, not for some special registrations (for example TDS/TCS).

---

## Part A. Before you start

### A1. Things to understand

**GST domain (week 1, about 4-6 hours).**

| Topic | What to know | Used by |
|---|---|---|
| GSTIN | 15 characters: 2-digit state code + PAN (Permanent Account Number, 10 characters) + entity number + `Z` + check character (mod-36) | `GSTIN_INVALID`, generator |
| CGST + SGST vs IGST | Intra-state supply (supplier state = place of supply) → CGST + SGST in equal halves. Inter-state → IGST | `TAX_SPLIT_WRONG` |
| Place of supply | Where the supply is treated as made; usually the buyer's location for goods delivered there | Intra vs inter-state |
| HSN / SAC | HSN classifies goods, SAC classifies services; each maps to a rate. Rates change over time, so the table is dated (see the rate note below) | `TAX_RATE_MISMATCH` |
| Tax invoice contents | Rule 46 of the CGST Rules lists the mandatory fields | `FIELD_MISSING` |
| Input tax credit (ITC) | The buyer can claim GST paid only if conditions hold (Section 16; GSTR-2B, the auto-drafted statement of supplier invoices) | Why it matters |
| Three-way match | Invoice vs PO vs goods receipt. **This prototype uses the bank payment in place of the goods receipt** | `PO_MISMATCH`, `PAYMENT_MISMATCH` |

Other acronyms: CBIC = Central Board of Indirect Taxes and Customs; CA = Chartered Accountant; B2B/B2C = business to business / to consumer.

**Rate note.** From 22 Sep 2025 (CBIC Notification 9/2025-Central Tax (Rate)), goods fall into seven CGST schedules. The main total rates are 5 / 18 / 40%, and 28% is kept for some goods such as tobacco. Before that date the rates were 5 / 12 / 18 / 28%. **Verification status lives in `config/hsn_rates.csv`** (`status`, `source_url` and `verified_on` per row). Currently the post-change rates for 9 goods codes are verified against the notification text; pre-change rows, the 4 SAC codes and `state_codes.yaml` are not yet verified.

Read rule texts from official CBIC and GST portal pages and record each source in `config/citations.yaml` (Part E).

**Engineering (learn as you go):** uv and pyproject (week 1) · Pydantic v2, SQLAlchemy 2 + Alembic, pytest + Hypothesis (week 1) · PDF/OCR basics and LLM structured output (week 2) · metrics: P/R/F1, PR-AUC, ECE, Brier (weeks 3-4) · LightGBM, calibration, SHAP, leakage (week 4) · FastAPI (week 5) · Next.js + shadcn/ui, Docker Compose (week 6).

### A2. Installs

Done. See [docs/v1/setup.md](docs/v1/setup.md), and run `uv run invoiceguard doctor` to check the machine.

### A3. Decisions already made

| Decision | Choice |
|---|---|
| Data | Synthetic and seeded for all training and published results. One exception: the private sanity set (Part F) |
| Positioning | Research prototype; local-first and private by default |
| UI | Next.js + shadcn/ui on a FastAPI backend |
| Database | SQLite |
| Privacy | **Local mode** by default. **Cloud mode** (Groq, Claude, cloud OCR) is opt-in and labelled as not private |
| Licences | Apache/MIT preferred; no AGPL (so no PyMuPDF) |
| Scope cut (EGM review, 1 Nov 2026) | No MCP server or autonomous agent; no RAG; no ML price model. See C2 |

---

## Part B. The pipeline, start to end

```
             ┌─────────────── INPUTS ───────────────┐
             │ invoice (PDF/JPG/PNG) · POs (CSV)    │
             │ bank statement (CSV) · config (YAML) │
             └───────────────────┬──────────────────┘
                                 ▼
 1. INGEST     save file, hash it (exact-duplicate check), audit "received"
                                 ▼
 2. EXTRACT    text PDF? ──yes──► pdfplumber
                  │ no
                  ▼
               OCR engine (PaddleOCR / Tesseract / GLM-OCR, chosen by the
               head-to-head rule in C2) ──► field mapper ──► ExtractedInvoice
               + confidence per field
                                 ▼
 3. RE-READ    fields below extraction.min_field_confidence (0.85)?
               ──► BLIND re-read of only those fields by the local LLM
                   (it sees the image crop, never the arithmetic target)
               two readings agree ──► keep the value (rules still fire on it)
               readings disagree  ──► status = needs_human_extraction
                                 ▼
 4. RULES      GSTIN · tax split · HSN rate · totals · required fields ·
               future date · place of supply · exact duplicate ──► findings
                                 ▼
 5. MATCH      rapidfuzz candidates ──► best PO + bank txn(s) + scores
               ──► PO_MISMATCH · PAYMENT_MISMATCH · DATE_SUSPECT (PO/payment)
                   · fuzzy duplicates · PRICE_ANOMALY (median-ratio rule)
                                 ▼
 6. RISK       LightGBM + calibration ──► probability, SHAP top reasons
                                 ▼
 7. EXPLAIN    template per finding code + cited passage from
               config/citations.yaml (LLM may rephrase, never picks the citation)
                                 ▼
 8. BRIEF      build_review_brief(): top PO/bank candidates + findings,
               one LLM call writes the reviewer brief   [cannot approve]
                                 ▼
 9. HUMAN      review screen ──► approve / reject / needs-fix + note
                                 ▼
10. RECORD     decision + all evidence ──► append-only audit log
```

The **field mapper** turns OCR words and boxes into named fields. It labels header fields with a label dictionary and assigns table cells to columns using the header row.

**Rules of the pipeline:**
- Exact rules always run before ML, and ML never overrides them. ML only adds a score and a ranking.
- No AI where code is exact: GSTIN is a checksum, rates are a CSV lookup, totals are arithmetic, and citations are a lookup table.
- The re-read never "fixes" numbers to make them add up. Every value it changes is written to the audit log, and G2 measures how many genuine arithmetic errors it masks.
- Only the human API route can write `approved`. The `actor` field in the audit log is set by the server, never by the caller.

Steps 7-9 are add-ons (Part H). The minimum version stops at step 6, plus a basic API route.

---

## Part C. Tech stack

| Job | Tool | Notes |
|---|---|---|
| Digital PDF text | **pdfplumber** | Always tried first |
| Scans and photos | **PaddleOCR (PP-OCR)**, **Tesseract**, **GLM-OCR via Ollama** | All three registered in `ENGINES`; the default is picked by the C2 rule |
| GSTIN | Python mod-36 checksum + state code + PAN shape; OCR-only repair | Proves the GSTIN is well-formed, not that it is registered |
| HSN / SAC rates | `config/hsn_rates.csv` with `effective_from`/`effective_to`, `status`, `source_url` and `verified_on` | Owner verifies against CBIC; reviewed with a CA |
| Citations | `config/citations.yaml`: finding code → document, section, passage, source URL, `verified_on` | Verified like the rate table |
| GST rules, arithmetic | Plain Python | |
| Matching | **rapidfuzz** + rules | Vendor name, amount, date, reference |
| Price anomaly | Unit price ÷ trailing median for the same supplier and HSN | Threshold in `settings.yaml` |
| Risk model | **LightGBM** + calibration (fitted on `val`) + **SHAP** | One ML component |
| Local LLM | **Qwen3.5-9B (4-bit) via Ollama** | Blind re-read, rephrasing explanations, reviewer brief |
| Dev / cloud LLM | **Groq** | Synthetic data only. Claude added only if a demo needs it |
| LLM switch | One `LLMProvider`, reading `EnvSettings.llm_provider` | Calls `guards.assert_cloud_allowed` before every cloud request |
| Data validation | Pydantic v2 | Every boundary |
| Storage + audit | **SQLite** via SQLAlchemy + Alembic | Audit table insert-only (DB triggers) and hash-chained |
| API | **FastAPI** | OpenAPI → TypeScript types |
| UI | **Next.js + shadcn/ui** | Queue, detail, decide, audit |
| Tests | **pytest** + Hypothesis; one Playwright smoke test | |
| Reference environment | `uv.lock` + `invoiceguard doctor` | Docker Compose is CPU-only (API + web) |
| Heavy evals | Kaggle | Only for models over 8 GB VRAM |

### C2. Alternatives considered

| Decision | Chosen | Rejected | Why | Revisit if |
|---|---|---|---|---|
| Default image OCR engine | Decided by measurement: highest header-field accuracy on `val` images (clean + mild), ties broken by p95 latency | Picking from public leaderboards | Our own data disagrees with the leaderboards: on `val`, Tesseract beats PaddleOCR on clean line items (81.8% vs 48.6%), probably because of a parser mismatch (Part H, week 3) | Re-decided after the line-item fix |
| Orchestration | `build_review_brief()`: deterministic gathering + one LLM call | MCP server + tool-calling agent | The matcher already gathers the candidates; MCP adds a server and a schema that nothing external uses; 8B models are unreliable at tool calling | An external MCP client needs to be demoed (then a thin read-only wrapper) |
| Citations | Verified lookup table per finding code | BGE-M3 / Qwen3-Embedding hybrid RAG | About 11 fixed codes, each mapping to a known provision; a lookup is exact and makes citations correct by construction | Free-text questions about GST become a feature |
| Price detection | Median-ratio rule | Linear regression vs LightGBM price model | The generator injects 2.5-4x the usual price, so a ratio catches it exactly; a model would score near-perfect and prove nothing | Real price data with gradual drift |
| Risk model | LightGBM + calibration | Logistic regression, isolation forest | Handles mixed tabular features and gives SHAP reasons; logistic regression is kept as the ablation baseline | Lift over logistic regression is within the confidence interval |
| Approval | Human only | Agent approves low-risk invoices | Accountability; the agent-approves design is what RESEARCH §1 warns against | Never |

---

## Part D. Data model

**Data-flow rule:** the operational DB holds only what the pipeline produced. Ground truth (`invoices.json`) and labels (`labels.json`) stay in the generated dataset files and are read only by `invoiceguard.evaluation`. "Rules on true fields" runs in memory on `domain.Invoice` objects.

Money is stored as integer paise; quantities and rates as exact decimal text.

| Table | Main fields |
|---|---|
| `suppliers` | id, name, gstin, state_code, typical_items, price_profile |
| `purchase_orders` | id, supplier_id, number, date, valid_until, items, total |
| `invoices` | id, supplier_id, supplier_gstin, number, date, buyer_gstin, place_of_supply, po_number, subtotal, cgst, sgst, igst, round_off, total, source_file, file_hash, extraction_confidence, status |
| `line_items` | id, invoice_id, description, hsn_sac, quantity, unit_price, tax_rate, amount |
| `bank_txns` | id, date, amount, reference, counterparty |
| `matches` | invoice_id, po_id, po_score |
| `payment_matches` | invoice_id, bank_txn_id, amount_allocated, score (**new, migration 0002, before week 4**: one invoice can be paid in several parts) |
| `findings` | id, invoice_id, code, severity, message, evidence, source (rule/matcher/model) |
| `risk_scores` | invoice_id, model_version, probability, top_features |
| `explanations` | finding_id, text, citation_doc, citation_section, citation_passage |
| `approvals` | id, invoice_id, decision (approved/rejected/needs_fix), reviewer, decided_at, note (history of decisions) |
| `audit_log` | id, timestamp, actor, action, inputs, outputs, prev_hash (insert-only, hash-chained) |

The `labels` table is dropped from the operational DB in migration 0002 (see the data-flow rule).

**Invoice status** (`invoices.status` is the only source of truth; `approvals` is the history):

| From | Event | To | Who |
|---|---|---|---|
| — | file uploaded | `received` | system |
| `received` | extraction done, all fields confident or confirmed | `extracted` | system |
| `received` | readings disagree | `needs_human_extraction` | system |
| `needs_human_extraction` | human enters the fields | `extracted` | human |
| `extracted` | rules + matching + risk done | `pending_approval` | system |
| `pending_approval` | decision | `approved` / `rejected` / `needs_fix` | human (API only) |
| `needs_fix` | supplier resubmits | `received` (new file, linked) | human |

---

## Part E. Findings

| Code | Check | Detector | Week | Severity |
|---|---|---|---|---|
| `GSTIN_INVALID` | Length 15, valid state code, PAN shape, 14th character `Z`, mod-36 check character | rule | 3 | error |
| `TAX_SPLIT_WRONG` | Same state → CGST = SGST, IGST = 0; different state → IGST only | rule | 3 | error |
| `TAX_RATE_MISMATCH` | Line rate = rate for its HSN/SAC on the invoice date (unknown or ambiguous HSN → info) | rule | 3 | error / info |
| `TOTAL_MISMATCH` | qty × price = amount; lines = subtotal; subtotal + tax + round-off = total (`rules.amount_tolerance` ₹1.00, `round_off_max` ₹0.50) | rule | 3 | error |
| `FIELD_MISSING` | Number, date, both GSTINs, place of supply, HSN/SAC per line. On extracted data, fires only when the label was **not found**, not when the value was unreadable (that case goes to `needs_human_extraction`). B2C mode drops buyer GSTIN | rule | 3 | error |
| `PLACE_OF_SUPPLY_SUSPECT` | Place of supply differs from the buyer's state (from the buyer GSTIN prefix) | rule | 3 | warn |
| `DATE_SUSPECT` | Date after `rules.as_of_date` (week 3); after payment or outside PO validity (week 4) | rule, then matcher | 3-4 | warn |
| `DUPLICATE` | Same file hash, or same supplier + number in the same financial year (week 3); near-duplicate on amount, date and items (week 4) | rule, then matcher | 3-4 | error / warn |
| `PO_MISMATCH` | No PO, or items/qty/price outside `matching` tolerances | matcher | 4 | warn |
| `PAYMENT_MISMATCH` | Allocated bank amounts or references disagree with the total | matcher | 4 | warn |
| `PRICE_ANOMALY` | Unit price ÷ trailing supplier-item median outside the threshold | statistical rule | 4 | warn |

### E2. Error taxonomy (generator → detector)

| Injected type | Kind | Expected finding | Detector | Held out? |
|---|---|---|---|---|
| GSTIN_INVALID, TAX_SPLIT_WRONG, TAX_RATE_MISMATCH, TOTAL_MISMATCH, FIELD_MISSING | hard | same code | exact rule | no |
| DUPLICATE | hard | `DUPLICATE` | exact rule (resend) / matcher (near) | no |
| PO_MISMATCH, PAYMENT_MISMATCH | hard | same code | matcher | no |
| PRICE_ANOMALY | hard | `PRICE_ANOMALY` | statistical rule | no |
| DATE_SUSPECT, PLACE_OF_SUPPLY_SUSPECT | hard | same code | exact rule | **yes** (`heldout_type` only) |
| SPLIT_INVOICE, NEAR_DUPLICATE, QTY_UNUSUAL, ROUND_TOTAL | soft | none (must pass every rule) | risk model only | no |
| PRICE_CREEP, NEW_SUPPLIER_LARGE | soft (series) | none | risk model only | no |

**Risk-model label:** an invoice is positive if it carries any injected error, hard or soft. H2 is scored on the soft-pattern subset, where rules can't help.

### E3. Rules interface (week 3)

- **Input:** one `RuleInvoice` model, with converters `from_domain(Invoice)` and `from_extracted(ExtractedInvoice)`. Buyer and supplier states are derived from the GSTIN prefixes when not printed.
- **Output:** a `Finding` Pydantic model (code, severity, message, evidence dict, source).
- **Entry point:** `run_rules(inv: RuleInvoice, ctx: RuleContext) -> list[Finding]`. `RuleContext` holds the rate table, settings, `as_of_date`, and (from week 4) PO lookup, bank transactions and prior invoices.
- **Reuse decision:** finding codes reuse the names from `generator/inject.py`. The arithmetic is **written again on purpose** and does not import the generator's `recompute`, so the generator and the rules can't share a bug.
- **Week-3 command:** `invoiceguard eval-rules --split val` writes `docs/v1/results/rules_<split>.md`.

---

## Part F. Synthetic data and splits

Seeded (`invoiceguard generate`, seed 42): 30 suppliers across 10 states, 6,000 base invoices plus injected extras, 20 procedural layouts (4 held out), half text PDFs and half images at clean / mild / heavy noise, a bank file with late payments, split payments and short references, and 17 error types (Part E2). Current counts are in [docs/v1/data.md](docs/v1/data.md).

| Split | What goes in it | Used for |
|---|---|---|
| `train` | Invoices from the 20 training suppliers (80%) | Fitting |
| `val` | Invoices from the same suppliers (20%) | Tuning, thresholds, calibration, engine choice |
| `test` | All invoices from 10 suppliers never seen in training; the only split with the 4 held-out layouts | Milestone results |
| `heldout_type` | Every invoice carrying `DATE_SUSPECT` or `PLACE_OF_SUPPLY_SUSPECT` | Generalisation to unseen error types |
| Phone-photo set (planned) | About 100 synthetic invoices printed and photographed | Extraction realism gap only |
| Private set | 20-30 of the Owner's own e-commerce invoices | Extraction + rules sanity check only |

The seen vs unseen layout comparison is made **within `test` only**, so a supplier effect isn't mistaken for a layout effect.

**Private sanity set (approved 1 Nov 2026)**, stored in `data/private/`:
- **Local only:** gitignored and in `.dockerignore`; cloud providers refuse files from it (`guards.assert_cloud_allowed`). The guard is path-based, so copying files elsewhere gets around it; don't.
- **Test only:** never used for training or tuning. Labelled by hand into `data/private/labels.json`.
- **Aggregates only:** results are published as aggregate numbers, with no images, names or GSTINs.
- **B2C mode:** these are mostly B2C invoices, so buyer GSTIN and PO rules are switched off for this set.

---

## Part G. Evaluation

Every published number comes from an `invoiceguard eval-*` command, which writes to `docs/v1/results/`.

### G1. Extraction head-to-head (same invoices for every variant)

| Variant | Pipeline |
|---|---|
| V-tess | Tesseract + field mapper |
| V-pp | PP-OCR + field mapper |
| V-glm | GLM-OCR + field mapper |
| V-best+reread | C2 winner + blind LLM re-read |
| V-vlm | Vision LLM reads the image directly (`qwen3.5:9b` if image input is confirmed, else run on Kaggle) |

Reported by file type, noise level and layout (seen/unseen):
- **Accuracy:** header fields; line items (row-detection P/R, and cell accuracy on matched rows); tax fields.
- **Speed and resources:** p50/p95 latency and peak VRAM.

### G2. Detection and ML

| Measure | Metric |
|---|---|
| Rules only | P/R/F1 per error type, on true fields and on extracted fields |
| Re-read masking | Share of genuine `TOTAL_MISMATCH` invoices whose error is lost after the re-read, by noise level |
| Matching | PO top-1 accuracy; payment allocation accuracy (all parts correct) |
| Ablation | Rules → + matching → + logistic regression → + LightGBM (PR-AUC, recall), reported separately for hard errors and soft patterns |
| Generalisation | Recall on `heldout_type` and on unseen suppliers |
| Calibration | Reliability curve, ECE (10 equal-width bins), Brier score; on `val` and `test`; uncalibrated vs calibrated |
| Explanations (add-on) | Every cited passage exists in `citations.yaml`, and every number in the text appears in the evidence (automatic, all findings) |
| System | p50/p95 end-to-end latency including model swaps; test count; coverage |

### G3. Hypotheses (each reported as pass or fail)

**Minimum version:**
- **H1.** On extracted fields from images, arithmetic rules flag ≥ 70% of invoices where an OCR error changed a number, on `test` (Wilson 95% CI reported).
- **H2.** On soft-pattern invoices from unseen suppliers (`test`), rules + matching + LightGBM beats rules + matching in PR-AUC, and the 95% bootstrap CI of the difference excludes 0.
- **H3.** ECE ≤ 0.05 on `test` after calibration.

**Add-on** (reported as "not run" if weeks 5-6 are cut):
- **H4.** 100% of explanations pass the automatic citation and number checks.
- **H5.** No code path other than the human API route can write `approved`. Checked by a test that calls every other route and function.

**Measurement, not a hypothesis:** recall on `heldout_type` is reported next to recall on seen types.

### G4. Evaluation protocol: pre-registered 1 Nov 2026, before any results

Changing a target means a dated note in this section saying why.

| Rule | Detail |
|---|---|
| Tuning | Only on `train` / `val`. `test` and `heldout_type` are scored once per milestone, at most 3 milestones (end of weeks 2, 4, 6). Every look is reported, with its commit hash |
| Uncertainty | Proportions get Wilson 95% intervals; F1, PR-AUC and ECE get 1,000-sample bootstrap intervals. Every number comes with its `n` |
| Field match | Text: exact after trimming and case-folding. Amounts: equal to the paisa. Dates: same day. GSTIN: exact |
| Line items | Predicted rows aligned to true rows by description similarity + amount; row-detection P/R reported separately from cell accuracy on matched rows |
| Speed | Seconds per page on the RTX 4060, hardware stated; warm per-stage and end-to-end including model swaps |

**Targets** (a miss is reported, not hidden):

| Measure | Target |
|---|---|
| Header fields, text PDFs | ≥ 98% |
| Header fields, clean images | ≥ 95% |
| Header fields, mild-noise images | ≥ 90% |
| Header fields, heavy-noise images | Reported only |
| Unseen vs seen layouts (within `test`, same file type) | Within 5 percentage points |
| Line-item cells, text PDFs | ≥ 97% |
| Line-item cells, clean images | ≥ 85% (*added 1 Nov 2026, before any test-split result, after val showed the gap*) |
| GSTIN repair | ≥ 80% restored, **0** wrong repairs on `test` |
| Rules on true fields: recall per exact-rule type (E2) | ≥ 95% |
| Rules on true fields: precision on clean invoices | ≥ 98% |
| PO top-1 match accuracy | ≥ 95% |
| H1-H5 | As in G3 |

*Dated note, 1 Nov 2026 (EGM review):* H1 and H2 got numeric thresholds, H6 became a measurement, the matching and image line-item targets were added, and line items are now row-aligned. All of this happened before any `test` or `heldout_type` result existed. Only validation numbers had been seen.

---

## Part H. Build order (6 weeks)

| Week | Build, in this order | Done when | Output |
|---|---|---|---|
| **1. Foundations + data** ✅ | GSTIN module, config, DB models + audit log, generator, splits, CLI | `generate` builds the dataset; tests green | [docs/v1/data.md](docs/v1/data.md) |
| **2. Extraction (core)** ✅ | pdfplumber, PaddleOCR and Tesseract engines; field mapper; GSTIN repair; `eval-extraction` | `extract <file>` returns a valid `ExtractedInvoice`; val table written | [docs/v1/results/extraction_val.md](docs/v1/results/extraction_val.md) |
| **3. Fix line items, then rules** ✅ | 1) Row-aligned line-item scoring 2) Word-level boxes from PaddleOCR (or a parser that accepts line boxes) 3) Re-run val and apply the C2 engine choice 4) Rules engine per E3, week-3 codes, table-driven + property tests 5) `eval-rules` 6) `LLMProvider` + blind re-read | Clean-image cells ≥ 85% on val; rules meet the G4 rule targets on val; `eval-rules` writes `rules_val.md` | `extraction_val.md`, `rules_val.md` |
| **4. Matching + risk** ✅ (no migration 0002: matching reads the dataset files) | Migration 0002 (`payment_matches`, drop `labels`); matcher (week-4 codes); price median rule; features; logistic regression + LightGBM; calibration on val; SHAP top 3; **milestone run on `test`** | Matching and risk results written; G4 targets checked | `matching_<split>.md`, `ablation_<split>.md`, `calibration_<split>.md` |
| **5. Explain + brief + API** *(add-on)* ✅ partly: fixed explanation sentences, no citations until verified; the stored review document replaces `build_review_brief()`; API tests are the e2e test | `citations.yaml` (verified); templates; `build_review_brief()`; FastAPI routes; e2e test | `test_e2e` passes: file → findings → brief → human decision → audit rows | API route table in `docs/v1/api.md` |
| **6. UI + ship** *(add-on)* ✅ partly: Streamlit review screen instead of Next.js (Owner's decision); no Docker Compose; demo script instead of a video; third milestone not used | Next.js queue / detail / decide / audit; Docker Compose (API + web, CPU); README; demo video; final milestone run | `docker compose up` works; CI green | Results page, 2-minute video |

**Week 4 decisions to fix before coding:** match score weights and the "matched" threshold; quantity tolerance; fuzzy-duplicate fields and threshold; feature list; price-ratio threshold. All go in `settings.yaml` and are set on `val` only.

**Minimum version (must ship): weeks 1-4, plus `POST /invoices` (upload → findings + risk JSON) and the `docs/v1/results/` tables.** Weeks 5-6 are add-ons. Each week is time-boxed: ship what works and move on. Anything new goes to "Future work".

**If a week slips:** the UI order is queue → detail → decide → audit view.

---

## Part I. Code layout

The repo is the source of truth for file names. These are the packages and their boundaries:

| Package (`src/invoiceguard/`) | Job | Boundary |
|---|---|---|
| `settings`, `config`, `guards`, `doctor`, `cli`, `logging_setup` | Validated settings, config loaders, privacy and verification guards, machine check, CLI | No business logic |
| `domain` | Ground-truth Pydantic models | No I/O |
| `generator/` | Synthetic data, layouts, rendering, noise, error injection, splits | Only writer of ground truth |
| `extraction/` | Engines (`ENGINES` dict), field mapper, GSTIN repair, pipeline | New engines are added to `ENGINES` |
| `rules/` | The 8 exact checks (`engine`, `checks`, `gstin`) | Pure functions; no DB, no LLM |
| `matching/`, `risk/`, `analysis` | PO match, bank reconciliation, supplier history; features, LightGBM, calibration, SHAP reasons | Read the dataset files; never the labels |
| `verdict`, `explain` | Misread or real error (blind re-read + rules referee); fixed explanation sentences | Never edits an invoice or removes a finding |
| `llm/` | `LLMProvider` (Ollama, Groq) | Calls the cloud guard |
| `evaluation/` | Scoring and stats; the only reader of labels | Writes `docs/v1/results/` |
| `db/` | Models, session, audit, migrations, loader | |
| `review`, `store`, `api`, `ui` | One upload end to end; storage; FastAPI routes; Streamlit screen | Only `store.record_decision`, called only by the decision route, can approve |

---

## Part J. Tests and CI

- Unit tests per package. Rules are table-driven with known-good and known-bad cases.
- Property tests: clean generated invoices produce no rule findings (soft-pattern invoices included); each injected hard error produces its expected code (E2).
- **Privacy:** `data/private/` is excluded from git and Docker; cloud providers refuse its files.
- **Audit:** UPDATE and DELETE are rejected; the chain verifies; forks are impossible.
- **Approval:** only the human API route writes `approved` (H5).
- E2E (week 5): file → findings → brief → human decision → audit rows.
- **CI** (`.github/workflows/ci.yml`): ruff, mypy, `pytest -m "not slow" --cov-fail-under=80` (80% overall, OCR group skipped), and a private-data check. Slow OCR tests run manually.

---

## Part K. Risks

| Risk | Handling |
|---|---|
| GST rates and rules change | CSV + `status` / `verified_on`; README states the date checked; results commands call `require_verified_config` |
| PaddleOCR / CUDA installation failures | Pinned versions, NVIDIA pip wheels, `doctor`. Known: Paddle is built for cuDNN 9.9, while the venv has 9.5 (upgrade pending) |
| The model learns the generator | Held-out types, suppliers and layouts; phone-photo set; stated plainly |
| Re-read hides real errors | Blind re-read; changed values logged; masking rate measured (G2) |
| Privacy leak via cloud mode | Local by default; cloud is opt-in with a "not private" badge |
| Overclaiming | Failed hypotheses are published; no 100% precision claims |
| Prompt injection via invoice text | Invoice text is data; the brief can't change state; only the human route approves |
| Doc polishing eats build time | Plan revisions are time-boxed to half a day |
| Schedule clash (Owner's other commitments) | Time-boxed weeks; minimum-version line |

## Part L. Known weaknesses

| Weakness | Mitigation | What it still can't fix |
|---|---|---|
| Synthetic data flatters results | Held-out layouts, suppliers and types; phone-photo set; private set column; a realism-gap table (clean → noisy → photo → private) | Real B2B messiness; stated in the README |
| ML adds little over rules | Soft patterns that rules can't see; ablation reported separately for hard errors and soft patterns | A small lift is reported as small |
| GST correctness depends on the Owner | Source URL + `verified_on` for every rate and citation; golden test file of hand-worked examples (week 3); one hour of review by a practising CA (fallback: a CA final-level student) | Rules change after the check date |
| Image line items are weak (val: PaddleOCR 48.6% clean) | Week 3 fix first; row-aligned scoring | — |
| Scope | Scope cut (C2), minimum-version line, time-box | Mitigated by process only |

---

## Progress log

Earlier entries are kept as history; superseded statements are marked.

### Week 1: foundations + data (done, 1 Nov 2026)
Built the GSTIN module, config, DB models (money in paise), the append-only hash-chained audit log, the synthetic generator, the DB loader and the CLI. GST slabs were corrected for GST 2.0, and the generator injects "stale rate" errors.
*Superseded:* "Alembic deferred" and "CI to do" (both done in hardening), and the 3,134-invoice dataset (raised to 6,000 base).

### Foundation hardening + installs (done, 1 Nov 2026)
- Validated settings.
- Privacy and verification guards.
- `doctor`.
- Alembic migration 0001 with the audit triggers.
- CI and pre-commit.
- Logging.

Fixed in review:
- `ROUND_TOTAL` edited the invoice before checking that the change was valid, which corrupted it silently.
- Decimals were truncated in the DB.
- "Future date" depended on the real clock; it now uses `as_of_date`.
- The audit chain could fork.
- `.env` was only found from the project folder.
- The buyer address showed the wrong city.

Installed (on F:, see [docs/v1/setup.md](docs/v1/setup.md)): Ollama with `qwen3.5:9b`, `qwen3.5:4b` and `glm-ocr:q8_0`; PaddlePaddle 3.2 GPU + PaddleOCR; Tesseract 5.4.
Review: [docs/Review by Ultra Code.docx](docs/Review%20by%20Ultra%20Code.docx), an earlier assistant review on a 1-5 scale.

### Week 2: extraction core (done, 1 Nov 2026, commit `5aafa80`)
**Built:**
- `extraction/` (schema, engines, field mapper, GSTIN repair, pipeline).
- `evaluation/` (scoring, Wilson intervals).
- CLI commands `extract` and `eval-extraction`.

**GSTIN repair rules:**
- Runs on OCR output only; pdfplumber text is reported exactly as printed.
- Fixes characters that don't fit the GSTIN shape using look-alike pairs (0/O, 1/I, 2/Z, 5/S, 6/G, 8/B and more), then searches single swaps against the checksum.
- Accepts a repair only when exactly **one** candidate is valid, with a cap of 512 candidates.
- Gives repaired values confidence 0.80, below the 0.85 review threshold, so a human always sees them.
- Simulated: 1 slip gives 99.3% repaired with 0 wrong; 2 slips give about 0.1% wrong.

**Fixed:**
- The renderer truncated cell text, so the PDFs disagreed with the ground truth.
- "Total before tax" was read as the total.
- Courier spacing split phrases.
- Description words fell into the Qty column.

**Measured on val** ([extraction_val.md](docs/v1/results/extraction_val.md)):
- Text PDFs: 100% on header fields and cells.
- PaddleOCR header fields: 99.6% clean, 95.4% mild, 41.7% heavy.
- PaddleOCR line-item cells: only 48.6% clean and 29.9% mild. Tesseract cells reach 81.8% on clean images.
- 126 fast + 2 slow tests pass.

**Not done (moved to week 3):** `LLMProvider`, blind re-read, GLM-OCR engine, vision-LLM variant. None of these blocks the rules engine, which runs first on true fields and `pdf_text` output.

### Week 3: line items + rules engine (1 Nov 2026, commits `c610781`, `18c6329`)
**Built:** row-aligned line-item scoring; PaddleOCR line boxes split into words, deskew, glued HSN codes, "GST" header; rules engine (E3) with the 8 week-3 checks; `eval-rules`; `LLMProvider` (Ollama, Groq) + blind re-read; the human-extraction gate (`needs_human_extraction`). Two generator bugs found by the rules and fixed (dataset regenerated).
**Measured on val** ([extraction_val.md](docs/v1/results/extraction_val.md), [rules_val.md](docs/v1/results/rules_val.md), [rules_heldout_type.md](docs/v1/results/rules_heldout_type.md)):
- PaddleOCR line-item cells: clean **48.6% → 99.2%** (target ≥ 85% met), mild 29.9% → 76.0%, heavy 2.4%.
- Rules on true fields and text PDFs: 100% recall on every week-3 type, 100% of clean invoices raise nothing (targets met). Held-out types: 100%.
- Rules on OCR'd images *without* the gate: many false FIELD_MISSING findings (clean-invoice precision 63.6% PaddleOCR, 28.8% Tesseract). The gate was added for this; **the gated rerun of `eval-rules` is still to do.**

### Plan revision after the EGM review (1 Nov 2026)
Recorded the scope cut (C2), the blind re-read, the rules interface (E3), the taxonomy and split tables, `payment_matches`, the data-flow rule, numeric hypotheses, row-aligned scoring and week-3 re-planning. Deliberately skipped as over-engineered for this scope: HMAC hash anchoring, auth on localhost, a conditional rate table, a model-swap manager, injection-suite categories, 150 explanations and a 50-case agent evaluation.

**Still on the Owner:** verify the pre-change rates, the SAC codes and `state_codes.yaml`; book the CA interview ([FIELDWORK_GUIDE.md](FIELDWORK_GUIDE.md)); decide on pushing to GitHub.

### Phase 0: gated rerun, checklist, secret scan (22 Nov 2026, commit `8e9cb8b`)
- `eval-rules` re-run with the human-extraction gate ([rules_val.md](docs/v1/results/rules_val.md)). PaddleOCR sends 59.7% of val images to a person; on the ones it checks automatically, clean invoices with no finding rise from 63.6% (no gate) to 97.7%. Tesseract sends 99.2% to a person, so it can't check anything on its own.
- [docs/gst_verification_checklist.md](docs/gst_verification_checklist.md): every unverified rate, SAC code and state code, with the official source to check it against.
- Secret scan: no secrets in the git history; `.env` is not tracked.

### Week 4: matching + risk (22 Nov 2026, commits `03ebfd1`, `3fd80e2`)
**Built:** PO match (exact number, else the closest PO from the same supplier); bank reconciliation (split payments, wrong reference, wrong amount; a payment is used once); supplier history (price anomaly, near-duplicates); 30 risk features; LightGBM + Platt calibration + SHAP top 3; logistic-regression baseline; `eval-matching`, `eval-risk`. Thresholds were set on `val` only (`settings.yaml`).
**Not done:** migration 0002. Matching reads the dataset files; the evaluation doesn't need the database.
**Measured on val** ([matching_val.md](docs/v1/results/matching_val.md), [risk_val.md](docs/v1/results/risk_val.md)): PO top 1 99.9%; clean invoices with no finding 100%; LightGBM and logistic regression tie (PR-AUC 0.996 vs 0.997). On val, the model adds nothing over the simple baseline.

### Milestone 2, end of week 4: `test` and `heldout_type` (22 Nov 2026)
Every look, with its commit. Nothing was tuned after any of them.

| What | Split | Commit | Report |
|---|---|---|---|
| Extraction | test | `5a855cc` | [extraction_test.md](docs/v1/results/extraction_test.md) |
| Rules + H1 | test | `1b67628` | [rules_test.md](docs/v1/results/rules_test.md) |
| Matching, risk (H2, H3) | test | `6830c8e` | [matching_test.md](docs/v1/results/matching_test.md), [risk_test.md](docs/v1/results/risk_test.md) |
| Matching + model flag rate | heldout_type | `6830c8e` | [matching_heldout_type.md](docs/v1/results/matching_heldout_type.md), [risk_test.md](docs/v1/results/risk_test.md) |

An earlier val run of `eval-risk` (`03ebfd1-dirty`, not committed) also printed the heldout_type flag rate (100%). Since then, `eval-risk` scores heldout_type only in the test run.

**Results:**
- **H1 fails.** Arithmetic flags 27.2% of image invoices where OCR changed a number. With the gate, 99.7% are flagged or sent to a person.
- **H2 passes.** Soft-pattern PR-AUC is 0.748 vs 0.288 for rules + matching.
- **H3 fails.** ECE is 0.133: calibration fitted on known suppliers doesn't carry over to new ones.
- **On unseen suppliers, LightGBM clearly beats logistic regression** (PR-AUC 0.886 vs 0.769), unlike on val. LightGBM was the pre-registered choice, so the model was not picked on test.
- **Other G4 targets on test are met:** PO top 1 99.9%, clean no-finding 99.9%, header fields 97.0% (clean) / 93.9% (mild), unseen layouts within 5 points on clean and mild images.
- **GSTIN repair on test was not measured:** the evaluation has no repair metric yet.

### Phase 3: verdict, upload API, review screen (22 Nov 2026, commits `cfddc17` to `c02c993`)
**Built:**
- Misread-vs-real-error verdict: a blind re-read of the header fields behind each finding, one LLM request per invoice, refereed by the single-invoice rules.
- `eval-verdict`.
- Fixed explanation sentences, with no citations until they are verified.
- FastAPI: upload, queue, detail, decision, audit verification.
- The review document is stored inside its audit event, so what the reviewer saw can't be edited.
- Streamlit review screen.
- Tests: H5 (every other route called; one caller of `record_decision`), AppTest on the screen against the real API.
- 219 fast tests, coverage 84%.

**Measured on val:** 201 findings on 165 image invoices (commit `f938d43`). Real errors called misread: 0 of 31 [0.0-11.0]. Misreads called real errors: 0 of 170 [0.0-2.2]. Correct labels: 62.9% of misreads, 61.3% of real errors; 37.3% left unsure. One second reading (INV000005) timed out and counts as unsure.
- The first run (commit `22107f9`) judged truth by error code only and reported one real error called a misread. On INV001399 the finding was about the buyer's GSTIN, which OCR misread; the injected error was in the supplier's GSTIN. The evaluation now compares the same problem (code plus party or field), and the near-duplicate from the history check is never called a real error (`f938d43`).
- The same invoice showed that GSTIN repair can turn a misprinted GSTIN into a valid one. Repaired values were already sent to a person; the screen now also shows the printed text next to them.

**Deviations from the plan:**
- Streamlit instead of Next.js (Owner's decision).
- No Docker Compose.
- No `citations.yaml` (H4 only partly run).
- The second reading uses the local model only, because an upload may be a real invoice.

**Still on the Owner:**
- Verify the GST config (checklist).
- Licence chosen: MIT (29 Nov 2026).
- Make the GitHub repo public when ready (it starts private).
- Book the CA interview.

## Working rules

- Publish results from synthetic data only.
- The private sanity set stays local, is never sent to cloud services, and is reported only as aggregates.
- No invented numbers.
- Rules before ML.
- Rates and citations live in config and are verified by the Owner.
- Keep the held-out types, suppliers and layouts held out.
- Only a human approves; nothing pays.
- Secrets live in `.env`.
- Disclaimer in the README and the UI.
- Local commits with conventional messages; never push, spend money or submit without the Owner's say-so.
