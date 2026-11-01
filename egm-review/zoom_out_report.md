# Stage 5: Zoom Out review of PLAN.md

Reviewer: egm-zoom-out (Skeptical Architect), fresh context, using the zoom-out standard.
Target: `PLAN.md`, lines 1-449. Background: README.md and RESEARCH.md, plus the files PLAN.md links to (docs/data.md, docs/setup.md, docs/results/extraction_val.md, config/settings.yaml, and parts of `src/`).
Not read: `docs/Review by Ultra Code.docx` (binary). The plan only cites it as history.

**Verdict:** No blockers. The problem is right, and the core rule "no AI where code is exact" (line 122) is sound. The main risks are:
- Later-stage parts that break that rule, or that exist mainly to tick a stack box: the MCP agent, two-model RAG, and an ML price model.
- One dead end in the data model: split payments can't be stored.
- Parts of the plan that no longer match the code or the week-2 results, which hides what to do next.

---

## Major findings

### M1. The agent and MCP server are speculative for work that plain code already does
**Lines:** 111-112, 144-145, 298, 357, 442

**Problem:**
- The plan admits the agent "isn't needed" and is "a helper, not the core" (line 442).
- Code makes the tool calls (line 357), so the LLM mostly just writes text.
- Collecting candidate POs, bank lines and supplier history is retrieval that the matcher already does.
- MCP adds a server, a tool schema and an orchestrator, but nothing outside the app connects to it.
- H5, "the agent never approves", is true by construction because no tool can approve. The prompt-injection test therefore checks a capability the agent doesn't have, not its behaviour.

**Suggested change:**
- Replace the MCP server and agent with one deterministic function, `build_review_brief(invoice_id)`. It gathers the matcher's top candidates and makes one `LLMProvider` call to write the reviewer brief and the draft supplier query.
- Move MCP to Future work, or describe it as a thin optional wrapper over the same read-only functions.
- Restate H5 as: "no code path other than the human API route can write `approved`".

### M2. Two-model hybrid RAG is too much for about 11 fixed rule codes
**Lines:** 108-109, 141, 248, 298, 444

**Problem:**
- Each finding code maps to a known provision, so choosing the citation is an exact lookup. Retrieving it breaks the plan's own "no AI where code is exact" rule.
- The plan runs BGE-M3 against Qwen3-Embedding, but RESEARCH.md §10.6/10.7 already picks Qwen3-Embedding.
- All this for a corpus of a few pages.

**Suggested change:**
- Add `config/citations.yaml`, which maps each finding code to a document, section and passage. Verify it the same way as `hsn_rates.csv` (source plus `verified_on`).
- The LLM may rephrase an explanation but never chooses the citation. Faithfulness becomes the existing check that every number in the text appears in the evidence.
- Keep retrieval only as an optional "related passages" feature after the minimum version, using one model, and drop the Hit@3 comparison.

### M3. An ML price model is over-built for how PRICE_ANOMALY is generated
**Lines:** 106, 140, 191, 247, 297

**Problem:**
- The generator injects PRICE_ANOMALY as a hard error at 2.5-4 times the supplier's usual price. A ratio to the supplier-item median catches that exactly.
- Comparing linear regression with LightGBM on it will produce near-perfect numbers that prove nothing, which weakens the plan's claim to honest evaluation.

**Suggested change:**
- Make it a statistical rule with the threshold in `settings.yaml`.
- Drop the "price model" and the price-baseline row in G2.
- Keep one ML part: the calibrated LightGBM risk score, measured on the soft patterns only.

### M4. The data model cannot store split payments
**Lines:** 165, 190, 205

**Problem:**
- The generator creates split payments on purpose.
- `matches` has one `bank_txn_id` per invoice, and `invoice_id` is the primary key (`db/models.py:135-141`).
- A correctly matched split payment therefore can't be stored. Either PAYMENT_MISMATCH fires on correct data, or the schema has to change in the middle of week 4.

**Suggested change:**
- Add a link table, `payment_matches(invoice_id, bank_txn_id, amount_allocated, score)`, and keep `po_id` and `po_score` on `matches`.
- Write the Alembic migration before week 4.

### M5. Ground truth and extracted values share the `invoices` table, and labels sit in the operational DB
**Lines:** 86-100, 162, 171, 243

**Problem:**
- `db/load.py` writes the generator's ground truth into `invoices`, and the pipeline writes extracted values into the same table. The plan never says which kind a row holds.
- Labels in the same DB that features read from is an easy path for test-set leakage.

**Suggested change:**
- The operational DB holds only what the pipeline produced.
- Ground truth and labels stay in the generated JSON files, and only the evaluation code reads them. "Rules on true fields" runs in memory.
- Drop the `labels` table, or move it to a separate eval DB.

### M6. The plan hasn't absorbed the week-2 results, so the next priority is unclear
**Lines:** 3, 279-285, 295, 301, 366-433

**Problem:**
- The status still says "final draft, waiting for approval", and the README says week 1.
- Image line-item cells score only 48.6% (PaddleOCR, clean) and 29.9% (PaddleOCR, mild). Tesseract reaches 81.8% on clean images.
- Likely cause: PaddleOCR returns line-level boxes, but the column parser expects word-level boxes (`extraction/engines.py:106-128`).
- G4 has no image line-item target, yet the next steps add more engines instead of fixing the table stage.

**Suggested change:**
- Add a dated week-2 log entry with these numbers and fix the status line.
- Make "fix image line items first" the first item in week 3.
- Add an image line-item target to G4, or mark it "reported only", with a dated note as G4's own rule requires.

### M7. The minimum-version line is undercut by targets that depend on the add-ons
**Lines:** 253-259, 301-303, 421-444

**Problem:**
- H4 and H5 are pre-registered, but they depend on the week 5-6 add-ons.
- Part L grows the add-ons further: 150 explanations and a 50-case agent evaluation.
- So the pre-registration commits the project to add-on scope, which defeats the time box.

**Suggested change:**
- Split G3 into minimum-version hypotheses (H1, H2, H3, H6) and add-on hypotheses (H4, H5). Report the add-on ones as "not attempted" if weeks 5-6 slip.
- Leave the Part L expansions out until the minimum version ships.

---

## Nits

- **N1 (lines 307-330):** The folder tree is already wrong.
  - Evaluation lives in `src/invoiceguard/evaluation/`, not `eval/`.
  - OCR lives in `extraction/engines.py`.
  - `domain.py`, `config.py`, `settings.py`, `guards.py`, `doctor.py` and `cli.py` are missing.
  - Results are written to `docs/results/*.md`.

  Replace the tree with one line per package giving its job and its boundary.
- **N2:** Stale or conflicting numbers:
  - about 3,000 invoices (line 198) vs 6,241;
  - "3 layouts" (line 294) vs 20;
  - Part L line 441's layout weakness, which is solved;
  - coverage 80/60 (line 347) vs an 80% CI floor (line 395);
  - `supplier_gstin` and `po_number` missing from Part D;
  - Alembic "deferred" (line 381) vs "done" (line 394).
- **N3 (lines 26, 295):** Legal and implementation detail sits in plan-level tables. Point to `hsn_rates.csv` and the code instead.
- **N4 (lines 61, 142-144, 151, 299, 356):**
  - Kaggle is needed only for a variant over 8 GB.
  - Build Ollama and Groq first, and add Claude only when a demo is scheduled.
  - The reference environment is the uv lock file plus `doctor`, not Docker.
  - Docker Compose should be CPU-only API and web.
- **N5 (lines 169, 173):** `invoices.status` and `approvals.status` both hold the human decision. Use one source of truth, or say one is a cache written in the same transaction.
- **N6 (lines 135, 295):** Record why GSTIN repair was built in-house rather than reused from `gst-einvoice-mcp` or `invoice-reader-openvino` (RESEARCH §5).

## Done well
- Rules run before ML, and ML never overrides them (lines 120-123).
- The minimum-version line, the time box, and the "Future work" rule (lines 301-303).
- G4 pre-registration, with confidence intervals and commit hashes.
- Privacy enforced in code and tests.
