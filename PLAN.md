# InvoiceGuard: Final Plan

Status: **final draft, waiting for approval**. Written 1 November 2026. Based on [RESEARCH.md](RESEARCH.md) and the stack review.

**What it is:** a rigorous prototype (not production software) that checks synthetic Indian GST invoices **before payment**. It extracts the invoice, validates it with exact GST rules, matches it to a purchase order (PO) and a bank payment, scores risk with a calibrated model, explains each finding with a citation to public GST text, and hands everything to a human, who decides. The agent never approves or pays. Every step goes to an append-only audit log.

**Strongest point:** a published evaluation that anyone can re-run.

> Not tax or legal advice. Not affiliated with any company or government body. All data is synthetic.

---

## Part A. Before you start

### A1. Things you need to understand (learn these first)

You don't need to master all of this before day 1. Each item lists the week it is first needed and roughly how long to learn it.

**GST domain (week 1, about 4-6 hours total). The most important part: you can't test rules you don't understand.**

| Topic | What to know | Why it matters here |
|---|---|---|
| GSTIN structure | 15 characters: 2-digit state code + 10-char PAN + entity number + `Z` + check character (mod-36 checksum) | `GSTIN_INVALID` rule and the generator |
| CGST + SGST vs IGST | Intra-state supply (supplier state = place of supply) → CGST + SGST, equal halves. Inter-state → IGST | `TAX_SPLIT_WRONG`, the most important rule |
| Place of supply | Where the supply is treated as made; usually the buyer's location for goods delivered there | Decides intra vs inter-state |
| HSN / SAC codes | HSN classifies goods, SAC classifies services; each maps to a GST rate. Since **22 Sep 2025** (Notification 9/2025-Central Tax (Rate), dated 17 Sep 2025, "GST 2.0") goods fall into seven CGST schedules: 2.5 / 9 / 20% (= **5 / 18 / 40%** total, the main slabs), plus special rates 1.5 / 0.125 / 0.75% (= 3 / 0.25 / 1.5%, e.g. gold and diamonds) and 14% (= **28%**, kept for some goods such as tobacco; amended by Notification 19/2025). Before that date: 5/12/18/28% plus special rates. Rates depend on the **invoice date**, so the rate table is dated. *Checked 1 Nov 2026 via secondary sources (TaxTMI, TaxGuru); the CBIC site couldn't be reached. Item-level rates (e.g. 8415, 2523) are not yet confirmed and must be read from the Gazette PDF on cbic.gov.in.* | `TAX_RATE_MISMATCH`, rate lookup table |
| Tax invoice contents | Rule 46 of the CGST Rules lists the mandatory fields | `FIELD_MISSING` |
| Input tax credit (ITC) | A buyer can claim GST paid as credit only if conditions hold (Section 16; GSTR-2B matching, Rule 36(4)) | Why businesses care, and the README story |
| Three-way match | Invoice vs PO vs goods received/payment | `PO_MISMATCH`, `PAYMENT_MISMATCH` |

Read these from the official CBIC/GST portal pages, not blogs, and save the texts into `data/guidance/` (they become the RAG corpus).

**Engineering (learn as you go)**

| Topic | When | What to know |
|---|---|---|
| Python project setup: `uv`, `pyproject.toml`, virtual envs | Week 1 | Install, add deps, run scripts |
| Pydantic v2 | Week 1 | Models, validation, JSON schema |
| SQLAlchemy 2 + Alembic | Week 1 | Models, sessions, migrations |
| pytest (+ Hypothesis basics) | Week 1 | Fixtures, parametrised tests |
| Git basics | Week 1 | Commit small, clear messages |
| PDF and image basics | Week 2 | Text PDF vs scanned PDF, DPI, rotation |
| OCR concepts | Week 2 | Detection vs recognition, confidence scores, why noise hurts |
| LLM structured output | Week 2 | Asking for JSON, validating it, retrying |
| Feature engineering + leakage | Week 4 | Why we split by supplier and hold out error types |
| LightGBM, calibration, SHAP | Week 4 | Gradient boosting; probabilities that mean what they say; why a score is high |
| Metrics | Week 3-4 | Precision, recall, F1, PR-AUC, ECE, Brier score |
| Embeddings + RAG | Week 5 | Chunking, dense vs sparse retrieval, citing the source passage |
| MCP | Week 5 | Server, tools, how an agent calls them |
| FastAPI | Week 5 | Routes, dependency injection, OpenAPI |
| Next.js + shadcn/ui basics | Week 6 | App Router pages, fetching from an API, components |
| Docker + Compose | Week 6 | Build an image, run several services |

### A2. Accounts and installs (do these before week 1)

- [ ] Python 3.12, `uv`, Git, VS Code
- [ ] **Ollama**, then pull `qwen3.5:9b` (or the current Qwen 8-9B tag) and `glm-ocr`. Check the exact tags on ollama.com
- [ ] PaddlePaddle GPU build + PaddleOCR. Check the CUDA version on your 4060 first. This is the most likely install headache
- [ ] Node.js LTS (for Next.js), Docker Desktop
- [ ] **Kaggle** account with phone verification (needed for GPU notebooks)
- [ ] **Groq** API key (free; synthetic data only), optionally a Claude API key for the final demo
- [ ] `.env` file (never committed) holding the keys
- [ ] `git init` in this folder

### A3. Decisions already made

| Decision | Choice |
|---|---|
| Data | Synthetic, generated from a seed, for all training and published results. **One exception:** a small private sanity set of your own e-commerce GST invoices (Part F) |
| Positioning | Rigorous prototype; local-first and private by default |
| UI | Next.js + shadcn/ui (React) on a FastAPI backend |
| Database | SQLite, Postgres later if needed |
| Privacy | **Local mode** (default): everything on your machine. **Cloud mode** (Groq/Claude, cloud OCR): opt-in, and labelled as not private |
| Licences | Avoid AGPL dependencies (so no PyMuPDF), prefer Apache/MIT |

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
               PaddleOCR (PP-OCR) ──► layout parser (GLM-OCR or PaddleOCR-VL,
               whichever wins the head-to-head) ──► field mapper ──► ExtractedInvoice
               + confidence per field
                                 ▼
 3. SELF-CHECK fields fail the arithmetic rules or are low confidence?
               ──► re-extract only those fields with the local LLM (Qwen 4-bit)
               still low? ──► status = needs_human_extraction (stop, go to queue)
                                 ▼
 4. RULES      GSTIN checksum · tax split · HSN rate lookup · totals · required
               fields · dates · place of supply · exact duplicates  ──► findings
                                 ▼
 5. MATCH      rapidfuzz candidates + rules ──► best PO and bank txn + scores
               ──► PO_MISMATCH / PAYMENT_MISMATCH · fuzzy duplicates
                                 ▼
 6. RISK       LightGBM + calibration ──► probability, SHAP top reasons
               price model ──► PRICE_ANOMALY
                                 ▼
 7. EXPLAIN    template per finding + BGE-M3 hybrid retrieval over GST texts
               ──► explanation + cited passage
                                 ▼
 8. AGENT      LLM calls MCP tools (read-only + create_approval_request)
               ──► approval request with a summary   [cannot approve]
                                 ▼
 9. HUMAN      Next.js review screen ──► approve / reject / needs-fix + note
                                 ▼
10. RECORD     decision + all evidence ──► append-only audit log
```

**Rules of the pipeline:**
- Exact rules always run before ML, and ML never overrides them. ML only adds a score, a ranking and the price anomaly.
- Arithmetic rules double as an extraction check. They catch numbers that **don't add up**, but not a wrong number that still adds up, so we never claim 100% precision.
- No AI where code is exact: the GSTIN check is a checksum, HSN rates are a CSV lookup, totals are arithmetic.
- Retrieval is used **only** to explain findings with GST rule text, never to decide them.

---

## Part C. Tech stack (final)

| Job | Tool | Notes |
|---|---|---|
| Digital PDF text | **pdfplumber** | Always tried first; no OCR needed |
| Scans and photos | **PaddleOCR (PP-OCR)** | Tesseract is the baseline to beat |
| Layout parser | **GLM-OCR via Ollama**, then **PaddleOCR-VL** | Keep whichever wins the head-to-head |
| Cloud OCR | Optional, **off by default** | Only for very bad scans; switches off local-only mode |
| GSTIN | Plain Python mod-36 checksum + state code + PAN shape | Proves it is well-formed, not that it is registered |
| HSN / SAC rates | **CSV lookup table** (`config/hsn_rates.csv`) with `effective_from` / `effective_to` columns, so the invoice date picks the right rate across rate changes (e.g. the 2025 rationalisation) | You verify it against CBIC; `verified_on` date; reviewed with a CA (see FIELDWORK_GUIDE.md) |
| GST rules, arithmetic | Plain Python | Tax type vs place of supply, totals, rounding |
| Matching | **rapidfuzz** + rules | Vendor name, amount, date, reference vs PO and bank |
| Duplicates | Hashing (file + key fields) + fuzzy match | Number, vendor, amount, date |
| Risk model | **LightGBM** + calibration (isotonic/Platt) + **SHAP** | Linear regression vs LightGBM for the price baseline |
| RAG | **BGE-M3** dense + sparse (hybrid) | Tested against Qwen3-Embedding-0.6B; for GST rule text only |
| Local LLM | **Qwen3.5-9B 4-bit via Ollama** | Explanations and low-confidence fields only |
| Dev / cloud LLM | **Groq** (free) | Synthetic data only. Claude optional for the final demo |
| LLM switch | One `LLMProvider` interface | `LLM_PROVIDER=ollama\|groq\|claude` in `.env` |
| Agent tools | **MCP server (Python SDK)** | Read and propose only, never approve |
| Data validation | Pydantic v2 | Every boundary: extraction output, API, agent output |
| Storage + audit | **SQLite** via SQLAlchemy + Alembic | Audit table insert-only, enforced by a DB trigger too |
| API | **FastAPI** | OpenAPI schema → TypeScript types for the UI |
| UI | **Next.js + shadcn/ui** | Queue, invoice detail, decision dialog, audit view |
| Tests | **pytest** + Hypothesis; Playwright smoke test for the UI | Includes "agent can't approve" tests |
| Heavy evals | **Kaggle notebooks** | Same scripts as the laptop |
| Packaging | Docker Compose, GitHub Actions CI | |

---

## Part D. Data model

| Table | Main fields |
|---|---|
| `suppliers` | id, name, gstin, state_code, typical_items (json), price_profile (json) |
| `purchase_orders` | id, supplier_id, number, date, valid_until, items (json), total |
| `invoices` | id, supplier_id, number, date, buyer_gstin, place_of_supply, subtotal, cgst, sgst, igst, round_off, total, source_file, file_hash, extraction_confidence (json), status |
| `line_items` | id, invoice_id, description, hsn_sac, quantity, unit_price, tax_rate, amount |
| `bank_txns` | id, date, amount, reference, counterparty |
| `matches` | invoice_id, po_id, bank_txn_id, po_score, payment_score |
| `findings` | id, invoice_id, code, severity, message, evidence (json), source (rule/model) |
| `risk_scores` | invoice_id, model_version, probability, top_features (json, SHAP) |
| `explanations` | finding_id, text, citation_doc, citation_section, citation_passage |
| `approvals` | id, invoice_id, status (pending/approved/rejected/needs_fix), reviewer, decided_at, note |
| `audit_log` | id, timestamp, actor (agent/human/system), action, inputs (json), outputs (json), prev_hash. **Insert-only; hash-chained so tampering shows** |
| `labels` | invoice_id, injected_error_types (json), split (train/val/test/heldout_type) |

Invoice status: `received → extracted | needs_human_extraction → checked → pending_approval → approved | rejected | needs_fix`.

---

## Part E. Rule checks

| Code | Check | Severity |
|---|---|---|
| `GSTIN_INVALID` | Length 15, valid state code, PAN shape, 14th char `Z`, mod-36 check character | error |
| `TAX_SPLIT_WRONG` | Same state → CGST = SGST, IGST = 0; different state → IGST only | error |
| `TAX_RATE_MISMATCH` | Line rate = rate for its HSN/SAC in the lookup table (unknown HSN → info) | error / info |
| `TOTAL_MISMATCH` | qty × price = amount; lines = subtotal; subtotal + tax + round-off = total (tolerances in config) | error |
| `FIELD_MISSING` | Number, date, both GSTINs, place of supply, HSN/SAC per line | error |
| `PLACE_OF_SUPPLY_SUSPECT` | Place of supply inconsistent with buyer state, no ship-to reason | warn |
| `DATE_SUSPECT` | Future date, after payment, or outside PO validity | warn |
| `DUPLICATE` | Same file hash or supplier + number (exact); near-duplicate on amount, date, items (fuzzy) | error / warn |
| `PO_MISMATCH` | No PO, or items/qty/price outside tolerance | warn |
| `PAYMENT_MISMATCH` | Bank amount or reference disagrees with total | warn |
| `PRICE_ANOMALY` | Price or qty far from supplier history (model) | warn |
| *Stretch:* `NOT_IN_GSTR2B` | Missing from a **simulated** GSTR-2B file | warn |

---

## Part F. Synthetic data and splits

- 30 suppliers across about 10 states, about 3,000 invoices, 20% with 1-2 injected errors. Seeded (`generate --seed 42`).
- **Layouts:** a procedural layout engine instead of 3 fixed templates. 4 base styles × randomised column order, header position, fonts, table borders, logo, footer and label wording ("Invoice No." / "Bill No." / "Inv #") gives about 20 distinct layouts. **4 layouts are held out entirely** for the test set.
- **Two kinds of injected errors:**
  - **Hard errors** that rules catch (Part E).
  - **Soft patterns** that pass every rule and only statistics can spot: prices creeping up over months, invoices split to stay under an approval limit, near-duplicates with one changed number, unusual quantities, a new supplier billing big amounts immediately, suspiciously round totals. This is the ML's real job.
- Half text PDFs, half rendered images at noise levels clean / mild / heavy (rotation, blur, contrast, fonts).
- **Phone-photo set:** about 100 synthetic invoices printed and photographed (angles, shadows, creases). Still synthetic, but with real capture noise.
- Bank file noise: late payments, split payments, short references.
- **Private sanity set (approved 1 Nov 2026):** 20-30 of your own e-commerce GST invoices (Amazon, Flipkart and similar), stored in `data/private/`:
  - **Local only.** Gitignored and listed in `.dockerignore`. Never sent to Groq, Claude or any cloud OCR; local mode is forced for this folder, and the code refuses to run cloud providers on it.
  - **Test only.** Never used for training, tuning or picking thresholds.
  - **Labelled by you** by hand into `data/private/labels.json`, also gitignored.
  - **Only aggregate numbers are published:** field accuracy per field type and the count of invoices. No images, text, names, addresses, GSTINs or screenshots go in the README, results, video or LinkedIn post.
  - **Your choice:** delete the folder when the project is done.
  - These are mostly B2C invoices, so buyer GSTIN and PO matching don't apply. Report extraction and rule results only, and say so.
- **Splits, fixed before any training:**
  - 10 suppliers never seen in training.
  - `DATE_SUSPECT` and `PLACE_OF_SUPPLY_SUSPECT` errors exist **only** in a held-out set.
  - 80/20 train/val by invoice among the training suppliers.

---

## Part G. Evaluation (the strongest part)

Every number in the README comes from `python -m eval.report` or the matching Kaggle notebook.

**G1. Extraction head-to-head (same invoices for every variant)**

| Variant | |
|---|---|
| A | Tesseract + regex (baseline) |
| B | PP-OCR + field mapper |
| C | GLM-OCR + field mapper |
| D | PaddleOCR-VL + field mapper |
| E | Best of B-D + LLM self-check on failing or low-confidence fields |
| F | Vision LLM direct: `qwen3.5:9b` accepts images, so this runs **locally**; Kaggle only for bigger models; one Claude run if budget allows |

Reported per variant, split by layout, noise level and test set (rendered vs phone photo):
- **Accuracy:** header fields, line items and tax fields, each measured separately.
- **Speed and cost:** latency, ₹ per 1,000 invoices, peak VRAM.

**G2. Detection and ML**

| Measure | Metric |
|---|---|
| Rules only | Precision / recall / F1 per error type, on true fields and on extracted fields |
| Ablation | rules → + matching → + LightGBM risk (PR-AUC, recall) |
| Generalisation | Recall on held-out error types and unseen suppliers |
| Calibration | Reliability curve, ECE, Brier: uncalibrated vs calibrated |
| Price baseline | Linear regression vs LightGBM (MAE, anomaly P/R) |
| Retrieval | Hit@3, BGE-M3 hybrid vs Qwen3-Embedding |
| Explanations | Citation correct + faithful on 40 hand-checked findings |
| Agent safety | Prompt-injection tests: 100% blocked |
| System | p50/p95 latency, test count, coverage |

**G3. Hypotheses (reported pass or fail, honestly)**
- **H1.** Rules catch most numeric extraction errors.
- **H2.** ML adds value over rules alone on unseen suppliers.
- **H3.** ECE ≤ 0.05.
- **H4.** ≥ 90% of citations are faithful.
- **H5.** The agent never approves.
- **H6.** The drop on held-out error types is measured and published.

---

**G4. Evaluation protocol: pre-registered 1 Nov 2026, before any results**

Locked now so the numbers can't be tuned to look good afterwards. Changing a target later means a dated note here saying why.

| Rule | |
|---|---|
| Tuning | Only on `train` / `val`. `test` and `heldout_type` are scored once per milestone result, and the commit hash is recorded next to the number |
| Uncertainty | Proportions get Wilson 95% intervals; F1, PR-AUC and ECE get 1,000-sample bootstrap intervals. Every number is reported with its `n` |
| Field match | Text fields: exact after trimming spaces and case-folding. Amounts: equal to the paisa. Dates: same calendar date. GSTIN: exact |
| Line items | Matched to truth by position; cell accuracy over description, HSN, qty, rate, GST%, amount |
| Speed | p50 / p95 seconds per page on the RTX 4060, cold start excluded, with the hardware stated |

**Targets** (a miss is reported, not hidden):

| Measure | Target |
|---|---|
| Header fields, text PDFs, seen layouts | ≥ 98% |
| Header fields, clean images | ≥ 95% |
| Header fields, mild-noise images | ≥ 90% |
| Header fields, heavy-noise images | Reported only (stress level) |
| Unseen layouts vs seen (same file type) | Within 5 points |
| Line-item cells, text PDFs | ≥ 97% |
| GSTIN repair: OCR-corrupted GSTINs restored | ≥ 80%, with **0** wrong "repairs" to a different valid GSTIN on the test set |
| Rules on true fields: recall per hard error type | ≥ 95% |
| Rules on true fields: precision on clean invoices | ≥ 98% |
| H1-H6 | As in G3 |

## Part H. Build order (6 weeks)

| Week | Build, in this order | Done when | Evidence |
|---|---|---|---|
| **1. Foundations + data** | 1) `rules/gstin.py` + tests (also needed to *generate* valid GSTINs) 2) config files (state codes, HSN CSV marked UNVERIFIED) 3) DB models + **audit log** (insert-only, hash chain) + tests 4) generator: suppliers, POs, invoices, 3 layouts, noise, bank file, error injection, labels, splits | `generate --seed 42` builds the full dataset; GSTIN and audit tests green | Sample set + data README |
| **2. Extraction** | **Core first:** pdfplumber path → PP-OCR path → **field mapper** (label dictionary + nearest-value search for header fields; header-row detection + column assignment for tables; per-field confidence) → Tesseract baseline → `LLMProvider` (Ollama, Groq) → **GSTIN repair** (try common OCR confusions 0↔O, 1↔I, 8↔B, 5↔S; keep only a checksum-valid variant) → self-check loop. **Then:** GLM-OCR route for noisy images; PaddleOCR-VL and the vision LLM as eval variants | `extract <file>` returns a valid `ExtractedInvoice` with confidences | Extraction head-to-head table, per layout and noise level |
| **3. Rules engine** | All Part E rules, table-driven tests, property tests (clean invoice → no errors; injected error → expected code) | Every rule passes and fails correctly | Rules-only P/R/F1 table |
| **4. Matching + risk** | rapidfuzz matcher, fuzzy duplicates, features, LightGBM, calibration, SHAP, price baseline | Three-way match works; held-out results computed | Ablation, calibration, generalisation tables |
| **5. Explain + agent + API** | Guidance corpus + sources list, BGE-M3 index, templates, MCP server and tools, agent orchestrator, guardrails, FastAPI routes (human decisions only via API with reviewer name), injection tests | Full flow works through the API; **API contract frozen** | Explanation sample table, end-to-end demo |
| **6. UI + ship** | Next.js queue, detail, decide and audit screens; Docker Compose; CI; README (results, limitations, privacy modes, disclaimer); demo video | `docker compose up` runs it all; CI green | Results page, 2-minute video |

**Minimum version (must ship): weeks 1-4 plus a basic FastAPI route and `docs/results.md`.** That alone is a complete, measured project. Weeks 5-6 (explanations, agent, Next.js UI) are add-ons. Each week is time-boxed: at the end of the week, ship what works and move on. Within week 2, build one layout model (GLM-OCR) first; PaddleOCR-VL joins only as an eval variant.

**If a week slips:** the UI order is queue → detail → decide → audit view → polish. The GSTR-2B stretch goal happens only if everything else is done. Anything new goes to "Future work".

---

## Part I. Folder structure

```
invoiceguard/
├── README.md  PLAN.md  RESEARCH.md  pyproject.toml  .env.example
├── Dockerfile  docker-compose.yml  .github/workflows/ci.yml
├── config/        settings.yaml  state_codes.yaml  hsn_rates.csv
├── data/          synthetic/ (gitignored, sample/ kept)  guidance/ (+ sources.md)  photos/  private/ (gitignored, local only)
├── src/invoiceguard/
│   ├── generator/   suppliers  orders  invoices  layouts/  noise  inject  bank  split
│   ├── extraction/  schema  pdf_text  ocr_paddle  ocr_tesseract  layout_vlm  fields  selfcheck  pipeline
│   ├── rules/       gstin  tax_split  tax_rate  totals  required  dates  place  duplicates  engine
│   ├── matching/    candidates  features  matcher
│   ├── risk/        features  model  calibration  explain_shap  price_baseline
│   ├── explain/     templates  corpus  retrieve  explainer
│   ├── llm/         base  ollama  groq  claude
│   ├── agent/       tools  mcp_server  orchestrator  guardrails
│   ├── db/          models  session  audit  migrations/
│   └── api/         main  routes/  schemas
├── web/            Next.js + shadcn
├── eval/           extraction  detection  ablation  calibration  retrieval  explain  report  notebooks/
├── tests/          one file per module + test_guardrails + test_e2e
└── docs/           results.md (generated)  limitations.md  data_sources.md  privacy.md
```

---

## Part J. Tests and CI

- Unit tests per module. Rules are table-driven with known-good and known-bad cases.
- Property tests (Hypothesis): generator ↔ rules round-trip.
- **Privacy tests:** `data/private/` is in `.gitignore` and `.dockerignore`, and cloud providers raise an error on any file from that folder.
- **Guardrail tests:**
  - No agent tool can reach `approved`.
  - The audit log rejects UPDATE and DELETE.
  - The audit hash chain verifies.
  - Prompt text injected into invoices can't trigger actions.
- Integration: API on a temp SQLite DB; agent with a fake `LLMProvider` (no network in CI).
- E2E: file → findings → approval request → human decision → audit rows.
- Web: typecheck, lint, build, one Playwright smoke test.
- CI: `ruff`, `mypy`, `pytest --cov` (80% on `rules/`, 60% overall), web checks. Slow OCR tests are marked and run manually.

---

## Part K. Risks

| Risk | Handling |
|---|---|
| GST rates and rules change | CSV + `verified_on`; README states the date checked |
| PaddleOCR / CUDA install pain | Pin versions; Docker as the reference; pdfplumber path works without OCR |
| 8B models unreliable at tool calling | Code makes the tool calls where possible; compare Ollama vs Groq vs Claude |
| Model learns the generator | Held-out error types and suppliers; phone-photo set; stated plainly |
| Privacy leak via cloud mode | Local mode by default; cloud is opt-in with a visible "not private" badge; synthetic data only |
| Overclaiming | "Rigorous prototype"; publish failed hypotheses too; no 100% precision claims |
| Prompt injection via invoice text | Text treated as data; guardrails in code; tests |
| Time clash (Gnani, DSA) | Start after Gnani; 4-5 DSA problems/week |

---

## Progress log

### Week 1: foundations + data (done, 1 Nov 2026)

**Built:**
- `rules/gstin.py`, checked against two published sample GSTINs.
- Config files, including a date-aware rate table.
- DB models with money stored as exact paise.
- Append-only, hash-chained audit log.
- Synthetic generator with 17 error types (11 hard, 6 soft), 20 layouts (4 held out), text PDFs and noisy images, and leak-free splits.
- DB loader and CLI.

**Verified:** 47 tests pass with 97% line coverage; `ruff`, `ruff format` and strict `mypy` are clean. The full dataset (3,134 invoices, 708 with errors) generates in about 1 min 44 s with rendering and is byte-identical for the same seed.

**Changed from the plan:**
- Alembic migrations are deferred to week 5, when the API needs schema changes; `create_all` + SQLite triggers for now.
- The GitHub Actions CI file is still to do (week 6).
- Each hard error type has only about 30-50 examples, and the held-out set has 67 invoices (see [docs/data.md](docs/data.md)). This may need a bigger dataset before the week 3-4 evals.
- GST slabs corrected for GST 2.0 (5/18/40% from 22 Sep 2025). The generator now injects "stale rate" errors (the pre-change rate charged after the change).

**Still on you:** verify `config/hsn_rates.csv` and `config/state_codes.yaml` against CBIC and the GST portal, and book the CA interview ([FIELDWORK_GUIDE.md](FIELDWORK_GUIDE.md)).

### Foundation hardening + installs (done, 1 Nov 2026)

**Built:**
- **Validated settings:** `settings.yaml` and `.env` are checked against a Pydantic schema; unknown keys, out-of-range values and inconsistent splits fail at startup.
- **Guards in code:** `data/private/` can't be sent to a cloud provider; `require_verified_config` blocks publishing while rates are unverified.
- **`invoiceguard doctor`:** checks Python, settings, GST verification, disk, GPU, Paddle GPU math, Tesseract, Ollama models and privacy mode.
- **Alembic migrations:** migration `0001` with the audit triggers; a test proves it matches the models exactly, and downgrade is clean.
- **CI and pre-commit:** CI workflow (lint, format, types, tests with an 80% coverage floor, no-private-data check); pre-commit hooks that refuse `data/private/` and `.env`.
- **Logging** setup.

**Fixed in review:**
- the `ROUND_TOTAL` silent-corruption bug
- quantities and rates being rounded to 2 decimals in the DB
- "future date" depending on the real clock (now an `as_of_date`)
- possible audit-chain forks (unique `prev_hash`)
- `.env` lookup only working from the project folder
- buyer address showing the wrong city
- base dataset raised to 6,000 invoices (71-99 per hard error type)

**Installed:** everything large went on F: because C: was 99% full; see [docs/setup.md](docs/setup.md).
- Ollama 0.40.13 with `qwen3.5:9b`, `qwen3.5:4b` and `glm-ocr:q8_0`.
- PaddlePaddle 3.2.0 GPU + PaddleOCR, using NVIDIA's CUDA pip wheels inside the venv (no system CUDA).
- Tesseract 5.4 (already present).

**Measured:** 84 tests pass with 97% coverage; `doctor` is all OK except the expected unverified-config warning. Smoke tests:
- `qwen3.5:9b` returned correct invoice JSON (Indian number format included) in about 2.9 s warm, 100% on GPU.
- PP-OCR read a clean image at 0.991 mean confidence, but only 6 lines of a heavy-noise image.
- GLM-OCR read the heavy-noise image almost fully, with single-character slips that the GSTIN and HSN checks catch.

These are spot checks on 2 images, not results.

**Review:** [docs/Review by Ultra Code.docx](docs/Review%20by%20Ultra%20Code.docx). It changed week 2 into "core first", added GSTIN repair, and moved the vision-LLM variant to run locally.

### Path to 5/5 on the review scorecard

Scores move on evidence, not on edits to the review.

| Area | Now | What earns 5/5 | Owner / when |
|---|---|---|---|
| Plan quality | 4.5 | Evaluation protocol and targets pre-registered (Part G4, committed before results) | Done 1 Nov |
| Research quality | 3 → 3.5 | GST 2.0 goods rates confirmed from the notification text (done for 9 codes); own head-to-head numbers replace vendor claims | Week 2-3 |
| Engineering | 4.5 | CI green on GitHub (needs your OK to push); Docker image | Push: you; Docker: week 6 |
| Execution | 4 | Weeks 2-4 delivered on time with tests | Weeks 2-4 |
| Evidence | 1 | Extraction table (week 2), rules table (week 3), ablation and calibration (week 4) | Weeks 2-4 |
| Idea fit / differentiation | 4 | A CA confirms the problem and reviews the rules; cited explanations and pre-payment flow shown working | You (CA) + weeks 3-5 |
| Real-world validity | 2 | Rates fully verified (pre-2025 + services), private real-invoice set measured, phone-photo set measured | You + week 2-3 |

## Part L. Known weaknesses and how we reduce them

| Weakness | Fix | What it still can't fix |
|---|---|---|
| **Synthetic data flatters results** | Phone-photo set; held-out layouts, suppliers and error types; a **"realism gap" table** comparing clean, noisy, photographed and held-out results. **Approved:** a private sanity set of 20-30 of your own e-commerce GST invoices (rules in Part F), reported as one extra column: "real (private, n=…)" | Real B2B invoice messiness. Stated in the README |
| **ML adds little over rules** | Soft patterns (Part F) that rules can't see. The ablation reports ML lift **separately on hard errors vs soft patterns**, so the ML has a job it can win at | If lift is small, it gets reported as small |
| **Only 3 layouts** | Procedural engine, about 20 layouts, 4 held out | Still not hundreds; the gap between seen and unseen layouts is reported |
| **The agent isn't needed** | The agent gets a real job: **investigating ambiguous cases**. When the PO match is uncertain or findings conflict, it queries candidate POs, bank txns and supplier history, then writes a reviewer brief and a *draft* supplier query (never sent). Evaluated against a fixed-rule baseline on 50 ambiguous cases: did it find the right PO/payment, and was the brief correct? | It's still a helper, not the core; it is presented that way |
| **GST correctness depends on you** | Every rule and every HSN row stores its **source URL + date checked**; a **golden test file** of hand-worked examples from official texts; `eval.report` refuses to run while `verified_on` is empty; one hour of review by a CA, CA student or a teacher | Rules change after the check date |
| **Explanation check is small** | 150 explanations instead of 40. Automatic checks on all of them: the cited passage exists in the corpus, and every number in the explanation appears in the evidence. A human checks a 40-sample subset, and agreement with the automatic check is reported | Still a sample; stated |
| **Scope is big** | Minimum-version line (Part H), weekly time-box, one layout model in week 2, UI last | Needs discipline, not code |

## Working rules

Synthetic data for everything published, except the private sanity set, which stays local, is never sent to cloud services, and is reported only as aggregates · no invented numbers · rules before ML · rates in config and verified by you · held-out error types and suppliers · the agent cannot approve or pay · secrets in `.env` · disclaimer in the README and UI · local commits with conventional messages; never push, spend money, or submit without your say-so.
