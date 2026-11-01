# Stage 6: Comprehension Test of PLAN.md

Reviewer: egm-comprehension (naive reader), fresh context, reading only PLAN.md.
FeatureRange: lines 1-289. DetailedRange: lines 290-449.

## What this proposes

InvoiceGuard is a local-first research prototype that checks synthetic Indian GST invoices before they are paid.

An invoice file goes through a fixed pipeline:
1. It is ingested and hashed.
2. Its fields are extracted: pdfplumber for text PDFs, PaddleOCR plus a layout parser for images.
3. Fields that fail arithmetic or have low confidence are re-extracted by a local LLM.
4. Exact Python rules check GSTIN, tax split, HSN rate, totals, required fields, dates and duplicates.
5. Fuzzy matching links the invoice to a PO and a bank transaction. A calibrated LightGBM model adds a risk score and price-anomaly flags.
6. Each finding gets an explanation, with a citation retrieved from GST texts.
7. An LLM agent with read-only MCP tools drafts an approval request.
8. A human approves it, rejects it, or marks it "needs fix" in a Next.js UI.

Every step is written to a hash-chained, insert-only audit log.

The main deliverable is a published evaluation that anyone can re-run. It covers:
- an extraction comparison across six variants;
- detection, ablation and calibration metrics;
- six hypotheses;
- targets registered in advance (G4).

The build takes six weeks. The minimum that must ship is weeks 1-4.

## How the existing system works, per this document

Week 1 and a hardening pass are done. What exists:
- a GSTIN checksum module;
- config files, including a date-aware HSN rate table that is still unverified;
- DB models that store money in paise;
- an append-only, hash-chained audit log;
- a seeded synthetic generator: 17 error types (11 hard, 6 soft), about 20 procedural layouts (4 held out), text PDFs and noisy images. The base dataset was later raised to 6,000 invoices;
- validated settings, privacy guards for `data/private/`, a `doctor` command, Alembic migration 0001, CI and pre-commit hooks, with 84 tests passing;
- Ollama (qwen3.5 and glm-ocr), PaddleOCR on GPU and Tesseract, installed and smoke-tested on two images.

According to the document, no evaluation results exist yet. HSN rates and state codes still need the user to verify them, and a CA interview still needs booking.

Note: the reviewer read only PLAN.md, not the files it links to.

## Findings

All findings are about the document; the reviewer marked none as blockers.

### Major

1. **Lines 198, 378, 383, 405: the dataset size contradicts itself.** Part F says about 3,000 invoices, but the log says 6,000. The held-out count (67) predates that change. **Fix:** update Part F and give current split sizes, or point to docs/data.md as the single source.
2. **Line 294 vs lines 199, 375, 441: "3 layouts" in week 1.** Elsewhere the plan says about 20, with 4 held out. **Fix:** update line 294 and reword the Part L row.
3. **Lines 171, 213-216, 235, 269: it's unclear how the splits fit together.** It doesn't say:
   - what makes up `test`;
   - whether holdouts overlap;
   - where the phone-photo and private sets sit.

   G1 also uses "test set" with a different meaning. **Fix:** add a split table to Part F: split name, how it's selected, size, and which measures use it.
4. **Lines 253-259 vs 265, 288: H1 and H2 have no pass/fail threshold, and H6 passes just by being measured.** **Fix:** give H1 and H2 numeric thresholds, and restate H6 as a measurement.
5. **Lines 249, 257 vs 444: the explanation sample size conflicts (40 vs 150).** It's unclear which set H4 is scored on. **Fix:** update G2 and name the set.
6. **Line 26 vs lines 386, 428: HSN verification status conflicts.** A1 says the rates are not yet confirmed. The scorecard says 9 codes are confirmed. **Fix:** keep one current statement and point to it from both places.
7. **Lines 91-92, 133, 295, 301: the layout parser's role is described three ways.** The head-to-head has no stated way to pick a winner. **Fix:** state one routing rule and one decision rule.
8. **Lines 111-112 vs 442: the agent's job and its evaluation differ between Part B and Part L.** Also:
   - "ambiguous" is undefined;
   - the 50-case evaluation isn't in G2/G4;
   - the tool list doesn't mention drafting a supplier query.

   **Fix:** align Part B with Part L, define "ambiguous" with a threshold, and add the evaluation to G2/G4.
9. **Line 301 vs Part G: the minimum version can't produce several pre-registered results.** H4, H5, Hit@3 and the agent evaluation all depend on week 5. **Fix:** mark which targets belong to the minimum version, and say the rest are reported as "not run" if cut.
10. **Lines 285, 295: the GSTIN repair rule is silent when several variants are valid.** **Fix:** state the tie rule.

    Note: this is already implemented. The code accepts only a unique valid candidate. The plan just doesn't say so.
11. **Lines 375, 384, 399: the error-type names in the log don't map to Part E.** For example, `ROUND_TOTAL` and "stale rate". **Fix:** add an error-type table: type, hard or soft, expected rule code, and whether it's held out.

### Nits

12. **Lines 381-382 vs 394-395, 347:** the log entries supersede each other without saying so, and the coverage floor conflicts (60/80 vs 80).
13. **Line 173:** the statuses `needs_human_extraction` and `needs_fix` have no exit or re-entry path.
14. **Lines 95-97:** the "low confidence" threshold isn't tied to a config key. It exists as `extraction.min_field_confidence`.
15. **Lines 92, 229-232 vs 295:** "field mapper" is used before it's defined.
16. **Lines 106, 140, 247:** it's unclear which price model ships.
17. **Acronyms not expanded:** PAN, CBIC, CA, GSTR-2B, B2B/B2C.
18. **Lines 3, 362, 419-421:** some references are unexplained:
    - "the stack review";
    - "Gnani" and "DSA";
    - who wrote "Ultra Code" and what its scale means.
19. **Throughout:** "you" means both the builder and the owner who approves. **Fix:** add a roles line.
20. **Line 29:** the three-way match definition mentions goods receipts, but the prototype has no goods-receipt data. It uses the bank payment instead.
21. **Line 263:** the structure is out of order. There's a stray rule before G4, and Part L comes after the progress log.

**Overall:** Parts A-G can be paraphrased and they connect. The problems are mostly:
- contradictions between the spec and the later progress log;
- evaluation definitions that the pre-registration depends on but that are underspecified: the splits, the hypotheses and the agent evaluation.
