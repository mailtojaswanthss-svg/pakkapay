# Stage 9: Implementation readiness of PLAN.md (lines 290-449)

The reviewers ran in fresh contexts, in parallel:
- `egm-implementation-readiness`: 4 blockers, 7 majors, 5 nits
- `egm-codebase-details`: 3 blockers, 9 majors, 5 nits
- `egm-style`: 9 majors, 16 nits

Duplicates are merged below. The tags show where each finding came from: R = readiness, B = codebase, W = style.

**Verdict: not ready.** Week 3 is close. Weeks 4-6 list components but not tasks, so an engineer would still have to make dozens of design choices. That fails the "zero decisions" test.

---

## 🔴 Blockers

### I1. The rules engine has no interface (R-B1, B-M7)
**Problem:**
- `domain.Invoice` (true fields) and `ExtractedInvoice` (`FieldValue[T]`, no buyer or supplier state) differ, and no adapter connects them.
- There is no `Finding` Pydantic model.
- No signature is defined.
- Nothing says whether rules reuse the generator's `HARD_CODES` and arithmetic, or reimplement them on purpose to avoid shared bugs.

**Fix:**
- Define one rules input model with converters from both types.
- Define `Finding` with code, severity, message, evidence and source.
- Define `run_rules(inv, ctx) -> list[Finding]`.
- Derive buyer state from the GSTIN prefix.
- Add a code-to-module table and an explicit reuse-or-reimplement decision.

### I2. Week 3 rules need data that only arrives in week 4 (R-B2)
**Problem:** These rules need the PO, bank or history data:
- DATE_SUSPECT
- DUPLICATE
- PO_MISMATCH
- PAYMENT_MISMATCH

Yet line 296 says "all Part E rules".

**Fix:** Split the work by week.
- **Week 3:** GSTIN_INVALID, TAX_SPLIT_WRONG, TAX_RATE_MISMATCH, TOTAL_MISMATCH, FIELD_MISSING, PLACE_OF_SUPPLY_SUSPECT, the future-date part of DATE_SUSPECT, and exact DUPLICATE.
- **Week 4:** everything else.

Also define a `RuleContext`, and exclude PRICE_ANOMALY from the rules recall target.

### I3. Week 4 (matching and risk) is unspecified (R-B3, B-M8)
**Problem:** These are not defined:
- match scoring weights and thresholds
- the quantity tolerance
- fuzzy duplicate settings
- the LightGBM label and features
- the calibration method and the split it's fit on
- how many SHAP reasons to show
- the price target
- the ablation definition

The plan also doesn't say:
- that the existing `Match`, `Finding`, `RiskScore` and `Label` models and the audit helpers should be reused;
- which dependencies are missing: rapidfuzz, lightgbm, shap and fastapi are not in `pyproject.toml`;
- whether migration 0002 is needed.

**Fix:** Write a week 4 spec that covers:
- every item above
- the new `settings.yaml` keys
- the output files
- the dependency group for each new library
- the migration plan

### I4. Week 5 (explain, agent, API) is unspecified (R-B4)
**Problem:** These are all missing:
- the corpus: `data/guidance/` is empty
- chunking, index location and the Hit@3 query set
- templates
- MCP tools
- the definition of "ambiguous"
- the baseline
- guardrails
- API routes

Without routes, "API contract frozen" can't be checked.

**Fix:**
- A route table with method, path, request and response.
- An MCP tool table.
- A numeric definition of "ambiguous".
- A corpus list with URLs.

Stage 5 suggested replacing RAG and MCP with `citations.yaml` and `build_review_brief`. If that's adopted, most of this goes away.

### I5. The progress log leaves out week 2 work that's already done (B-B1, R-M1)
**Problem:** Commit 5aafa80 built the extraction core:
- schema, engines, fields, GSTIN repair, pipeline
- the evaluation and CLI commands
- `extraction_val.md`

These are not built yet:
- `LLMProvider`
- the self-check
- the GLM-OCR route
- PaddleOCR-VL
- the vision LLM

A fresh engineer could rebuild the core or start week 3 without knowing which week 2 items are still open.

**Fix:**
- Add a "Week 2 (partial)" entry with the measured numbers.
- Say what is still open and whether it blocks week 3.
- Say whether week 3 evaluates rules on `pdf_text` only.

### I6. The Part I folder tree contradicts the code (B-B2, R-N2, W-15)
**Problem:**
- The tree lists files that don't exist: `generator/suppliers` and `orders`; `extraction/ocr_*` and `layout_vlm`.
- Engines actually live in `engines.py` (`ENGINES` dict).
- Evaluation is in `src/invoiceguard/evaluation/`, not `eval/`.
- Results are in `docs/results/*.md`.
- These modules are missing from the tree: `cli`, `config`, `settings`, `guards`, `doctor`, `domain`, `logging_setup`, `db/migrate`, `db/load`.

**Fix:** Redraw the tree from the repo and tag each entry as exists, create or modify. New engines go into `ENGINES`.

### I7. The "verified_on" guard claim is false (B-B3, R-M5)
**Problem:**
- No `eval.report` exists.
- `guards.require_verified_config` is never called.
- `eval-extraction` writes results without any guard.

**Fix:**
- Name the CLI commands that must call the guard, for example a future `eval-rules`.
- Say whether extraction-only evaluations are exempt.
- Name the output path and when the test and heldout_type runs happen.

---

## 🟡 Majors

### I8. "Done when" cells can't be tested (W-4, R-N5, W-5)
**Problem:** "Every rule passes", "three-way match works", "full flow works" and "a basic FastAPI route" have no pass condition.

**Fix:**
- **Week 3:** the G4 rule targets are met.
- **Week 4:** the matcher and risk results are written to a named file.
- **Week 5:** `test_e2e` passes from file to audit rows.
- **Minimum version:** name the route, for example `POST /invoices` returning findings JSON.

### I9. Part L commitments aren't scheduled (R-M2)
**Problem:** These have no week, no "done when" and no output file:
- the golden test file
- the phone-photo set
- private-set labelling
- the realism-gap table
- the 50-case agent evaluation
- 150 explanations
- agreement reporting

**Fix:** Schedule each one, or delete it (Stage 8 recommends deleting the agent and explanation expansions).

### I10. Self-check and `LLMProvider` should reuse existing code (B-M3)
**Problem:** Several pieces already exist:
- `low_confidence_fields()`
- `min_field_confidence` (0.85)
- `FieldValue.note` and `raw`
- `EnvSettings.llm_provider` and the API keys
- `ModelSettings`
- `assert_cloud_allowed`
- `check_ollama`

The groq and anthropic SDKs aren't in `pyproject.toml`.

**Fix:** State the reuse, call the cloud guard before every cloud call, and add the dependencies.

Note: the Stage 7 C3 self-check fix still applies.

### I11. FIELD_MISSING on extracted data is ambiguous (R-M3)
**Problem:** A field that wasn't read looks the same as a field that's absent. The B2C private set will always fire the rule.

**Fix:** Choose one rule and document it:
- skip invoices marked `needs_human_extraction`;
- fire only when the label wasn't found; or
- add a B2C mode.

### I12. PLACE_OF_SUPPLY and DATE inputs are undefined (R-M4)
**Problem:**
- No data model has a ship-to field.
- `as_of_date` exists only in the generator manifest, not in the rules settings.

**Fix:**
- Drop the ship-to clause or add the field.
- Add `rules.as_of_date`, or name its source.

### I13. Week 6 UI and shipping are thin (R-M6)
**Problem:** These are not specified:
- the fields and actions on each screen
- the OpenAPI-to-TypeScript generator
- the Compose services: GPU pass-through, and Ollama inside or outside the container
- the smoke-test path

**Fix:**
- One line per screen.
- A list of Compose services.
- A Compose setup that runs the API and web on CPU only (Stage 5 N4).

### I14. Coverage target conflicts with CI (R-M7, B-M4, W-2)
**Problem:** Part J says 80% on `rules/` and 60% overall. `ci.yml` enforces 80% overall.

**Fix:** Pick one and update the other.

### I15. Stale facts (B-M1, M5, M6, M9, W-1, W-3, R-N1)
- **Week 2 order:** line 295 and line 301 contradict each other.
- **Layouts:** "3 layouts" should be 20 with 4 held out. Also fix the Part L row.
- **"Changed from the plan" bullets:** the ones about Alembic and CI deferrals, 3,134 invoices and 67 held-out invoices are now false.
- **Test count:** "84 tests" needs a fresh count.

### I16. The GSTIN repair description is out of date (B-M2)
**Problem:** The plan only lists 4 character pairs. The code works differently:
- it uses more look-alike pairs;
- it fixes the shape first, then does a single-swap checksum search;
- it accepts only a unique valid candidate;
- it caps candidates at 512;
- it sets repaired values to confidence 0.80;
- it runs on OCR output only.

**Fix:** Document these rules. The "0 wrong repairs" target depends on them.

### I17. Ownership and writing (W-6, W-7, W-8, W-9)
- **"you":** define an "Owner" role and use it throughout.
- **Line 449 (working rules):** split it into bullets.
- **"Ambiguous" cases:** define them for the 50-case agent evaluation, or delete that evaluation.
- **Reviewer:** "a CA, CA student or teacher" should be "a practising CA, with a CA final-level student as fallback".

---

## 🟢 Nits (merged)

- **Status ownership (line 173):** say which week owns the status transitions and which audit actions are written.
- **Round-trip test:** define which codes are allowed on soft-pattern invoices.
- **"6 soft" error types:** this is really 4 soft plus 2 series.
- **`extraction_val.md` commit:** it says `d4d3606-dirty`. Regenerate it on a clean commit.
- **CSV columns:** the CSV has a `status` column as well as `verified_on`.
- **Folder tree:**
  - Show the root as the repo folder, and include `.pre-commit-config.yaml`.
  - "One file per module" isn't true.
- **Line 301:** the duplicate GLM-OCR sentence.
- **Terms to define:** "self-check loop" and "polish".
- **GSTR-2B:** add a link.
- **UNVERIFIED and `verified_on`:** these name one mechanism; describe it once.
- **"Round-trip":** describe it in plain words.
- **`llm/claude`:** no week is scheduled for it.
- **Informal phrases:** "install pain" and "rigorous".
- **"Gnani" and "DSA":** explain them.
- **`ROUND_TOTAL` bug:** add a description.
- **Dataset-size change:** it's in the wrong section.
- **OCR smoke-test claims:** they aren't quantified.
- **Scorecard:** it has no scale and sits in the wrong place.
- **"150 instead of 40":** rephrase.
- **Filler lines:** lines 442 and 445.

---

## Traceability

| Item | Raw findings |
|---|---|
| I1 | R-B1, B-M7 |
| I2 | R-B2 |
| I3 | R-B3, B-M8 |
| I4 | R-B4 |
| I5 | B-B1, R-M1 |
| I6 | B-B2, R-N2, W-15 |
| I7 | B-B3, R-M5 |
| I8 | W-4, W-5, R-N5 |
| I9 | R-M2 |
| I10 | B-M3 |
| I11 | R-M3 |
| I12 | R-M4 |
| I13 | R-M6 |
| I14 | R-M7, B-M4, W-2 |
| I15 | B-M1, B-M5, B-M6, B-M9, W-1, W-3, R-N1 |
| I16 | B-M2 |
| I17 | W-6, W-7, W-8, W-9 |
| Nits | R-N3, R-N4, B nits, W-10 to W-14, W-16 to W-25 |
