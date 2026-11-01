# Consolidated review of PLAN.md (EGM, stages 5-9)

- **Target:** `PLAN.md` (449 lines). Feature spec: lines 1-289. Implementation plan: lines 290-449.
- **Mode:** interactive, all rubrics.
- **Reviewers:** 9, each in a fresh context and none run twice: zoom-out (×2), comprehension, design, structural, style (×2), readiness, codebase details.
- **Per-stage reports:**
  - [zoom_out_report.md](zoom_out_report.md)
  - [comprehension_report.md](comprehension_report.md)
  - [critic_report.md](critic_report.md)
  - [intermediate_zoom_out_report.md](intermediate_zoom_out_report.md)
  - [implementation_readiness_report.md](implementation_readiness_report.md)

## Bottom line

The core idea holds up under review:
- exact rules before ML;
- a human always decides;
- pre-registered evaluation with confidence intervals;
- privacy enforced in code.

Nobody challenged the problem or the architecture. The weaknesses are elsewhere:

1. **Too much scope in the add-ons.** The MCP agent, two-model RAG and the ML price model each break the plan's own "no AI where code is exact" rule. Each one also produces review findings that disappear if it is cut.
2. **The document has drifted from the code and the results.** Week 2 is missing from the log. The folder tree is wrong. Counts are stale (3,000 vs 6,241 invoices; 3 vs 20 layouts). There are false claims about guards and coverage.
3. **Weeks 3-6 are not ready to build.** There is no rules interface. Some rules need data from week 4. Weeks 4-5 list components but not their designs.
4. **The pre-registration is weaker than it says.** H1 and H2 have no thresholds. Matching has no metric. Hypotheses that depend on optional work are locked as targets.

One real design bug came out of the review (C3). The planned LLM self-check, which re-reads fields that fail arithmetic, would hide genuine arithmetic errors. It is not built yet, so it costs nothing to fix now.

## Action list (deduplicated, in priority order)

### 🔴 Do first

| # | Action | Covers |
|---|---|---|
| A1 | **Decide the scope and record it.** The agent + MCP becomes `build_review_brief()`. RAG becomes a verified `config/citations.yaml`. The price model becomes a median-ratio rule. Delete the Part L expansions (150 explanations, the 50-case agent evaluation). | S5 M1-M3, M7; S8 §4.1; makes S7 C14, C16 and S9 I4, I9 largely moot |
| A2 | **Fix the self-check design.** The re-read is blind to the arithmetic target. If two reads agree, the rule fires. Log every changed value. Measure the masking rate. | S7 C3, S8 |
| A3 | **Define the rules interface.** One input model with converters from `Invoice` and `ExtractedInvoice`. A `Finding` model. `run_rules(inv, ctx)`. A `RuleContext`. The week 3 / week 4 code split. A decision on reusing the generator code. | S9 I1, I2 |
| A4 | **Add a dated G4 note tightening the pre-registration.** Numeric H1 and H2; H6 becomes a measurement; separate minimum-version and add-on hypotheses; a PO/payment matching-accuracy row; an image line-item target or "reported only". | S6 #4, #9; S7 C4; S8 §4.3 |
| A5 | **Add a week 2 log entry and re-plan.** Record what is done and what is open, with the val numbers. Make fixing image line items the first week 3 task (row-aligned scoring plus PaddleOCR word boxes). | S5 M6; S7 C18; S9 I5 |

### 🟡 Then

| # | Action | Covers |
|---|---|---|
| A6 | Add an error-taxonomy table: type, hard or soft, detector, expected code, held out or not. Also define the LightGBM label. | S6 #11; S7 C10 |
| A7 | Add a split table: name, contents, n, use. Compare layouts within `test` only. | S6 #3; S7 C9 |
| A8 | Data model: a `payment_matches` link table; labels kept out of the operational DB; one status field; exit paths for each status. | S5 M4, M5, N5; S7 C11 |
| A9 | Write a week 4 spec (matching weights and thresholds, features, calibration, output files, dependencies, migration 0002) and a week 6 spec (screens, Compose services). | S9 I3, I13 |
| A10 | Add a short **Problem / Goals / Non-goals / Limits and trust assumptions** section. Reword the audit-log claim to "detects casual edits". State that `actor` is set by the server. | S7 C2, C5, C13, C14 (light versions, per S8) |
| A11 | Add an alternatives table with 4-5 rows (layout parser, orchestration, citations, price detection, risk model), including head-to-head decision rules. | S7 C1, C15 (downgraded per S8) |
| A12 | Make the "done when" criteria testable. Name the minimum-version route. Wire `require_verified_config` into the results commands, or correct the claim. | S9 I7, I8 |
| A13 | Rewrite the folder tree as a package list taken from the repo. | S5 N1; S9 I6 |
| A14 | Reconciliation pass. Fix the status line and disclaimer, the counts, the coverage target vs CI, the stale "changed from plan" bullets, the GSTIN repair description, the test count and the `extraction_val.md` commit. Point numbers to `docs/data.md` and `docs/results/`. | S6 #1, #2, #5, #6, #12; S7 C6-C8; S9 I14-I16 |

### 🟢 Polish (time-box)

| # | Action |
|---|---|
| A15 | **Writing.** Cut the self-praise. Use one voice and define an "Owner" role. Turn the working rules into bullets. Make G1-G4 real headings. Expand the acronyms. Explain Gnani and DSA. Give the scorecard a scale. |

## Recommended not to do (over-engineered for a 6-week solo prototype, per Stage 8)

- HMAC or external hash anchoring
- authentication on the approve route
- a read-only DB connection for the agent
- a conditional (price-band) rate table
- a GPU model-swap manager
- prompt-injection category suites
- 150 explanations
- the 50-case agent evaluation
- reorganising Parts K and L

## Corrections the reviewers didn't know about

These issues are already handled in the code. Only the plan text is out of date:
- **GSTIN repair tie rule:** a repair is accepted only when exactly one candidate is valid. Repaired values get confidence 0.80, below the 0.85 review threshold.
- **`supplier_gstin` and `po_number`:** both already exist in `db/models.py`.
- **`min_field_confidence` (0.85):** already exists in `settings.yaml`.

## Suggested effort

About half a day for A1-A5 and A14, which unblock week 3. Do A6-A13 just before the week each one affects. Do A15 in the same pass as A14 and don't spend longer on it.
