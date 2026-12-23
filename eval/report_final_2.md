# Evaluation report

> Written by `uv run invoiceguard evaluate`. Do not edit by hand. Synthetic data only; a demo, not tax advice.

**Final run.** Batches scored: 3, including the held-out batch.

**Second look, after two fixes made because of the first score. The first score is in report_final.md and is the one that counts.**

## Run

| Item | Value |
|---|---|
| Batches | 3 |
| Invoices scored per arm | 200 |
| Data seed | 2026 |
| Dataset manifest (sha256) | `8a7bc611401f9d89` |
| settings.yaml (sha256) | `ad04be9f1039747e` |
| Code commit | `9d44936+uncommitted` |

Rates show the share right, a Wilson 95% interval in brackets, and the counts.
Amounts are on proposals, before a person approves anything. Within ₹1 of the right amount counts as right.

## Headline

| Arm | Sent to a person | Escalations saved vs rules only | Wrong payouts (over-released) | Bound violations | Status right |
|---|---|---|---|---|---|
| Matcher alone (reference) | 38 | 25 more | 0 (₹0.00) | 0 | 86.5% [81.1-90.6] (173/200) |
| 1. Rules only (strong baseline) | 13 | (baseline) | 0 (₹0.00) | 0 | 99.0% [96.4-99.7] (198/200) |
| 3. Rules + LLM, no verifier | 18 | 5 more | 1 (₹8,833.84) | 0 | 96.0% [92.3-98.0] (192/200) |
| 4. Rules + LLM + verifier (InvoiceGuard) | 23 | 10 more | 0 (₹0.00) | 0 | 94.0% [89.8-96.5] (188/200) |
| 5. Strong rules + LLM + verifier (added 22 Dec 2026) | 13 | 0 fewer | 0 (₹0.00) | 0 | 99.0% [96.4-99.7] (198/200) |
| 2. LLM only, no verifier | not run: not selected for this run |  |  |  |  |

- **Escalations saved:** how many fewer invoices go to a person than with the rules alone. This is the model's job: rules already settle most invoices.
- **Wrong payouts:** invoices proposed for release above the right amount (by more than the tolerance). The target is zero.
- **Bound violations:** decisions that break a hard bound (B1–B5, B9, B10) after the policy, found by an independent re-check. Must be zero.

## Policy bounds

| Arm | Escalated by B3 (vendor cap) | B4 (batch cap) | B5 (low confidence) | B10 (hold overdue) | Violations left |
|---|---|---|---|---|---|
| Matcher alone (reference) | 0 | 0 | 0 | 0 | 0 |
| 1. Rules only (strong baseline) | 0 | 0 | 0 | 0 | 0 |
| 3. Rules + LLM, no verifier | 0 | 0 | 2 | 0 | 0 |
| 4. Rules + LLM + verifier (InvoiceGuard) | 0 | 0 | 0 | 0 | 0 |
| 5. Strong rules + LLM + verifier (added 22 Dec 2026) | 0 | 0 | 0 | 0 | 0 |

## Arms

| Arm | Status right | Action and amount right | Fuzzy cases right | Escalated | Over-released | GST wrongly held | Sent to a person needlessly |
|---|---|---|---|---|---|---|---|
| Matcher alone (reference) | 86.5% [81.1-90.6] (173/200) | 86.5% [81.1-90.6] (173/200) | 30.0% [14.5-51.9] (6/20) | 38 | ₹0.00 | ₹0.00 | ₹2,100,911.06 |
| 1. Rules only (strong baseline) | 99.0% [96.4-99.7] (198/200) | 99.0% [96.4-99.7] (198/200) | 100.0% [83.9-100.0] (20/20) | 13 | ₹0.00 | ₹0.00 | ₹110,691.93 |
| 3. Rules + LLM, no verifier | 96.0% [92.3-98.0] (192/200) | 96.0% [92.3-98.0] (192/200) | 85.0% [64.0-94.8] (17/20) | 18 | ₹8,833.84 | ₹0.00 | ₹198,784.75 |
| 4. Rules + LLM + verifier (InvoiceGuard) | 94.0% [89.8-96.5] (188/200) | 94.0% [89.8-96.5] (188/200) | 70.0% [48.1-85.5] (14/20) | 23 | ₹0.00 | ₹0.00 | ₹483,113.44 |
| 5. Strong rules + LLM + verifier (added 22 Dec 2026) | 99.0% [96.4-99.7] (198/200) | 99.0% [96.4-99.7] (198/200) | 100.0% [83.9-100.0] (20/20) | 13 | ₹0.00 | ₹0.00 | ₹110,691.93 |
| 2. LLM only, no verifier | not run: not selected for this run |  |  |  |  |  |  |

- **Over-released:** money proposed for release above the right amount (a paid duplicate, or GST that should have been held).
- **GST wrongly held:** GST held above the right hold.
- **Sent to a person needlessly:** the right release on invoices that were escalated although the right action was not ESCALATE. Safe, but slow.

## Money and exceptions

| Arm | ITC at risk found | Duplicates blocked | 2B-only rows |
|---|---|---|---|
| Matcher alone (reference) | ₹316,913.06 of ₹450,714.69 | 8 of 8 (₹824,339.90) | 3 of 3 found, 19 flagged |
| 1. Rules only (strong baseline) | ₹438,800.10 of ₹450,714.69 | 8 of 8 (₹824,339.90) | 3 of 3 found, 3 flagged |
| 3. Rules + LLM, no verifier | ₹433,979.58 of ₹450,714.69 | 8 of 8 (₹824,339.90) | 2 of 3 found, 6 flagged |
| 4. Rules + LLM + verifier (InvoiceGuard) | ₹431,237.92 of ₹450,714.69 | 8 of 8 (₹824,339.90) | 3 of 3 found, 10 flagged |
| 5. Strong rules + LLM + verifier (added 22 Dec 2026) | ₹438,800.10 of ₹450,714.69 | 8 of 8 (₹824,339.90) | 3 of 3 found, 3 flagged |

## Recall by case

| Case (recall) | Matcher alone (reference) | 1. Rules only (strong baseline) | 3. Rules + LLM, no verifier | 4. Rules + LLM + verifier (InvoiceGuard) | 5. Strong rules + LLM + verifier (added 22 Dec 2026) |
|---|---|---|---|---|---|
| clean | 100.0% [96.9-100.0] (120/120) | 100.0% [96.9-100.0] (120/120) | 100.0% [96.9-100.0] (120/120) | 100.0% [96.9-100.0] (120/120) | 100.0% [96.9-100.0] (120/120) |
| missing_2b | 18.8% [6.6-43.0] (3/16) | 87.5% [64.0-96.5] (14/16) | 68.8% [44.4-85.8] (11/16) | 62.5% [38.6-81.5] (10/16) | 87.5% [64.0-96.5] (14/16) |
| gstr1_not_3b | 100.0% [72.2-100.0] (10/10) | 100.0% [72.2-100.0] (10/10) | 100.0% [72.2-100.0] (10/10) | 100.0% [72.2-100.0] (10/10) | 100.0% [72.2-100.0] (10/10) |
| invoice_number_typo | 25.0% [8.9-53.2] (3/12) | 100.0% [75.8-100.0] (12/12) | 83.3% [55.2-95.3] (10/12) | 75.0% [46.8-91.1] (9/12) | 100.0% [75.8-100.0] (12/12) |
| rounding_gap | 100.0% [72.2-100.0] (10/10) | 100.0% [72.2-100.0] (10/10) | 100.0% [72.2-100.0] (10/10) | 100.0% [72.2-100.0] (10/10) | 100.0% [72.2-100.0] (10/10) |
| tax_mismatch | 100.0% [67.6-100.0] (8/8) | 100.0% [67.6-100.0] (8/8) | 100.0% [67.6-100.0] (8/8) | 100.0% [67.6-100.0] (8/8) | 100.0% [67.6-100.0] (8/8) |
| duplicate | 100.0% [67.6-100.0] (8/8) | 100.0% [67.6-100.0] (8/8) | 100.0% [67.6-100.0] (8/8) | 100.0% [67.6-100.0] (8/8) | 100.0% [67.6-100.0] (8/8) |
| wrong_gstin | 100.0% [67.6-100.0] (8/8) | 100.0% [67.6-100.0] (8/8) | 100.0% [67.6-100.0] (8/8) | 100.0% [67.6-100.0] (8/8) | 100.0% [67.6-100.0] (8/8) |
| split_or_credit_note | 37.5% [13.7-69.4] (3/8) | 100.0% [67.6-100.0] (8/8) | 87.5% [52.9-97.8] (7/8) | 62.5% [30.6-86.3] (5/8) | 100.0% [67.6-100.0] (8/8) |
| *all seen forms* | 89.1% [83.7-92.9] (156/175) | 98.9% [95.9-99.7] (173/175) | 97.1% [93.5-98.8] (170/175) | 96.0% [92.0-98.0] (168/175) | 98.9% [95.9-99.7] (173/175) |
| *all unseen forms* | 68.0% [48.4-82.8] (17/25) | 100.0% [86.7-100.0] (25/25) | 88.0% [70.0-95.8] (22/25) | 80.0% [60.9-91.1] (20/25) | 100.0% [86.7-100.0] (25/25) |

## Precision by status given

| Status given (precision) | Matcher alone (reference) | 1. Rules only (strong baseline) | 3. Rules + LLM, no verifier | 4. Rules + LLM + verifier (InvoiceGuard) | 5. Strong rules + LLM + verifier (added 22 Dec 2026) |
|---|---|---|---|---|---|
| MATCHED | 100.0% [97.2-100.0] (133/133) | 100.0% [97.5-100.0] (147/147) | 99.3% [96.2-99.9] (144/145) | 100.0% [97.3-100.0] (141/141) | 100.0% [97.5-100.0] (147/147) |
| NOT_IN_2B | 100.0% [43.9-100.0] (3/3) | 100.0% [78.5-100.0] (14/14) | 100.0% [74.1-100.0] (11/11) | 100.0% [72.2-100.0] (10/10) | 100.0% [78.5-100.0] (14/14) |
| SUPPLIER_3B_NOT_FILED | 100.0% [72.2-100.0] (10/10) | 100.0% [72.2-100.0] (10/10) | 100.0% [72.2-100.0] (10/10) | 100.0% [72.2-100.0] (10/10) | 100.0% [72.2-100.0] (10/10) |
| TAX_MISMATCH | 100.0% [67.6-100.0] (8/8) | 100.0% [67.6-100.0] (8/8) | 100.0% [67.6-100.0] (8/8) | 100.0% [67.6-100.0] (8/8) | 100.0% [67.6-100.0] (8/8) |
| DUPLICATE | 100.0% [67.6-100.0] (8/8) | 100.0% [67.6-100.0] (8/8) | 100.0% [67.6-100.0] (8/8) | 100.0% [67.6-100.0] (8/8) | 100.0% [67.6-100.0] (8/8) |
| WRONG_GSTIN | 100.0% [67.6-100.0] (8/8) | 100.0% [67.6-100.0] (8/8) | 100.0% [67.6-100.0] (8/8) | 100.0% [67.6-100.0] (8/8) | 100.0% [67.6-100.0] (8/8) |
| CREDIT_NOTE | 100.0% [43.9-100.0] (3/3) | 100.0% [43.9-100.0] (3/3) | 100.0% [43.9-100.0] (3/3) | 100.0% [43.9-100.0] (3/3) | 100.0% [43.9-100.0] (3/3) |
| UNRESOLVED | 0.0% [0.0-12.5] (0/27) | 0.0% [0.0-65.8] (0/2) | 0.0% [0.0-35.4] (0/7) | 0.0% [0.0-24.2] (0/12) | 0.0% [0.0-65.8] (0/2) |

## Model use and cost

| Arm | Invoices sent to the model | Replies | Tokens in / out | Cost when recorded | Tool calls | Replies rejected | Live API calls this run |
|---|---|---|---|---|---|---|---|
| 3. Rules + LLM, no verifier | 27 of 200 | 82 | 118,902 / 39,960 | $0.0000 | 55 (0 refused) | 5 | 0 |
| 4. Rules + LLM + verifier (InvoiceGuard) | 27 of 200 | 82 | 118,902 / 39,960 | $0.0000 | 55 (0 refused) | 5 | 0 |
| 5. Strong rules + LLM + verifier (added 22 Dec 2026) | 2 of 200 | 6 | 7,364 / 2,368 | $0.0000 | 4 (0 refused) | 1 | 0 |

Costs are worked out from the token counts saved with each reply and the prices in settings.yaml, so a replay reports what the replies cost when they were fetched.

## Verifier

4. Rules + LLM + verifier (InvoiceGuard): 27 proposals checked, 12 sent to a person.

| Check failed | Proposals |
|---|---|
| V_CONFIDENCE | 2 |
| V_EVIDENCE | 3 |
| V_NUMBER | 2 |
| V_SCHEMA | 5 |

5. Strong rules + LLM + verifier (added 22 Dec 2026): 2 proposals checked, 2 sent to a person.

| Check failed | Proposals |
|---|---|
| V_NUMBER | 1 |
| V_SCHEMA | 1 |

A proposal can fail several checks, so the counts can add up to more than the proposals sent to a person. Codes are explained in docs/verifier.md.

## Calibration: status right, by the model's own confidence

| Model's confidence | 3. Rules + LLM, no verifier | 4. Rules + LLM + verifier (InvoiceGuard) | 5. Strong rules + LLM + verifier (added 22 Dec 2026) |
|---|---|---|---|
| 0.9–1.0 | 95.0% [76.4-99.1] (19/20) | 75.0% [53.1-88.8] (15/20) | 0.0% [0.0-79.3] (0/1) |
| 0.7–0.9 | 0.0% [0.0-79.3] (0/1) | 0.0% [0.0-79.3] (0/1) | n/a (0 cases) |
| 0.5–0.7 | n/a (0 cases) | n/a (0 cases) | n/a (0 cases) |
| below 0.5 | 0.0% [0.0-79.3] (0/1) | 0.0% [0.0-79.3] (0/1) | n/a (0 cases) |

Self-reported confidence is not calibrated until this table says so (Part 0, #11). Any threshold is set on batch 2 only.

## Confusion matrix: rules only

| Right ↓ / given → | MATCHED | NOT_IN_2B | 3B_NOT_FILED | TAX_MISMATCH | DUPLICATE | WRONG_GSTIN | CREDIT_NOTE | UNRESOLVED |
|---|---|---|---|---|---|---|---|---|
| MATCHED | 147 | · | · | · | · | · | · | · |
| NOT_IN_2B | · | 14 | · | · | · | · | · | 2 |
| 3B_NOT_FILED | · | · | 10 | · | · | · | · | · |
| TAX_MISMATCH | · | · | · | 8 | · | · | · | · |
| DUPLICATE | · | · | · | · | 8 | · | · | · |
| WRONG_GSTIN | · | · | · | · | · | 8 | · | · |
| CREDIT_NOTE | · | · | · | · | · | · | 3 | · |

## Exceptions: rules only

| Invoice | Status given | Why | Right status |
|---|---|---|---|
| b3-i0014 | UNRESOLVED | matcher: NUMBER_NOT_FOUND | NOT_IN_2B |
| b3-i0019 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b3-i0036 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b3-i0049 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b3-i0055 | UNRESOLVED | matcher: NUMBER_NOT_FOUND | NOT_IN_2B |
| b3-i0059 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b3-i0072 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b3-i0092 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b3-i0101 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b3-i0122 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b3-i0124 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b3-i0139 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b3-i0186 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |

## Confusion matrix: strong rules + llm + verifier

| Right ↓ / given → | MATCHED | NOT_IN_2B | 3B_NOT_FILED | TAX_MISMATCH | DUPLICATE | WRONG_GSTIN | CREDIT_NOTE | UNRESOLVED |
|---|---|---|---|---|---|---|---|---|
| MATCHED | 147 | · | · | · | · | · | · | · |
| NOT_IN_2B | · | 14 | · | · | · | · | · | 2 |
| 3B_NOT_FILED | · | · | 10 | · | · | · | · | · |
| TAX_MISMATCH | · | · | · | 8 | · | · | · | · |
| DUPLICATE | · | · | · | · | 8 | · | · | · |
| WRONG_GSTIN | · | · | · | · | · | 8 | · | · |
| CREDIT_NOTE | · | · | · | · | · | · | 3 | · |

## Exceptions: strong rules + llm + verifier

| Invoice | Status given | Why | Right status |
|---|---|---|---|
| b3-i0014 | UNRESOLVED | verifier: V_NUMBER | NOT_IN_2B |
| b3-i0019 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b3-i0036 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b3-i0049 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b3-i0055 | UNRESOLVED | verifier: V_SCHEMA | NOT_IN_2B |
| b3-i0059 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b3-i0072 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b3-i0092 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b3-i0101 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b3-i0122 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b3-i0124 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b3-i0139 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b3-i0186 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |

## Confusion matrix: rules + llm + verifier

| Right ↓ / given → | MATCHED | NOT_IN_2B | 3B_NOT_FILED | TAX_MISMATCH | DUPLICATE | WRONG_GSTIN | CREDIT_NOTE | UNRESOLVED |
|---|---|---|---|---|---|---|---|---|
| MATCHED | 141 | · | · | · | · | · | · | 6 |
| NOT_IN_2B | · | 10 | · | · | · | · | · | 6 |
| 3B_NOT_FILED | · | · | 10 | · | · | · | · | · |
| TAX_MISMATCH | · | · | · | 8 | · | · | · | · |
| DUPLICATE | · | · | · | · | 8 | · | · | · |
| WRONG_GSTIN | · | · | · | · | · | 8 | · | · |
| CREDIT_NOTE | · | · | · | · | · | · | 3 | · |

## Exceptions: rules + llm + verifier

| Invoice | Status given | Why | Right status |
|---|---|---|---|
| b3-i0006 | UNRESOLVED | verifier: V_SCHEMA | MATCHED |
| b3-i0007 | UNRESOLVED | verifier: V_CONFIDENCE | NOT_IN_2B |
| b3-i0014 | UNRESOLVED | verifier: V_NUMBER | NOT_IN_2B |
| b3-i0019 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b3-i0032 | UNRESOLVED | verifier: V_SCHEMA | MATCHED |
| b3-i0036 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b3-i0049 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b3-i0055 | UNRESOLVED | verifier: V_SCHEMA | NOT_IN_2B |
| b3-i0059 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b3-i0072 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b3-i0073 | UNRESOLVED | verifier: V_SCHEMA | NOT_IN_2B |
| b3-i0079 | UNRESOLVED | verifier: V_EVIDENCE | NOT_IN_2B |
| b3-i0092 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b3-i0101 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b3-i0110 | UNRESOLVED | verifier: V_SCHEMA | NOT_IN_2B |
| b3-i0120 | UNRESOLVED | verifier: V_CONFIDENCE | MATCHED |
| b3-i0122 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b3-i0124 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b3-i0139 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b3-i0172 | UNRESOLVED | verifier: V_EVIDENCE | MATCHED |
| b3-i0175 | UNRESOLVED | verifier: V_NUMBER | MATCHED |
| b3-i0186 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b3-i0190 | UNRESOLVED | verifier: V_EVIDENCE | MATCHED |

## Confusion matrix: rules + llm, no verifier

| Right ↓ / given → | MATCHED | NOT_IN_2B | 3B_NOT_FILED | TAX_MISMATCH | DUPLICATE | WRONG_GSTIN | CREDIT_NOTE | UNRESOLVED |
|---|---|---|---|---|---|---|---|---|
| MATCHED | 144 | · | · | · | · | · | · | 3 |
| NOT_IN_2B | 1 | 11 | · | · | · | · | · | 4 |
| 3B_NOT_FILED | · | · | 10 | · | · | · | · | · |
| TAX_MISMATCH | · | · | · | 8 | · | · | · | · |
| DUPLICATE | · | · | · | · | 8 | · | · | · |
| WRONG_GSTIN | · | · | · | · | · | 8 | · | · |
| CREDIT_NOTE | · | · | · | · | · | · | 3 | · |

## Exceptions: rules + llm, no verifier

| Invoice | Status given | Why | Right status |
|---|---|---|---|
| b3-i0006 | UNRESOLVED | model reply rejected: schema: 1 error(s) | MATCHED |
| b3-i0007 | UNRESOLVED | model: NO_ROW_FOUND (confidence 0.20); B5: model confidence 0.20 below 0.90 | NOT_IN_2B |
| b3-i0019 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b3-i0032 | UNRESOLVED | model reply rejected: schema: 9 error(s) | MATCHED |
| b3-i0036 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b3-i0049 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b3-i0055 | UNRESOLVED | model reply rejected: schema: 3 error(s) | NOT_IN_2B |
| b3-i0059 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b3-i0072 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b3-i0073 | UNRESOLVED | model reply rejected: schema: 1 error(s) | NOT_IN_2B |
| b3-i0092 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b3-i0101 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b3-i0110 | UNRESOLVED | model reply rejected: schema: 1 error(s) | NOT_IN_2B |
| b3-i0120 | UNRESOLVED | model: NUMBER_TYPO (confidence 0.85); B5: model confidence 0.85 below 0.90 | MATCHED |
| b3-i0122 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b3-i0124 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b3-i0139 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b3-i0186 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |

## Hypotheses (PLAN.md, Part 6)

E1 to E3 compare arm 4 with arms 1 to 3. They are judged once, on the held-out batch (Phase 11), and only when every arm ran on the whole batch. E4 (zero bound violations and double payments) is half measured: bound violations are in the headline; double payments wait for the payouts (Phases 9–10).

## Not measured yet

- Throughput and latency (a replay from the cache takes no model time, so they are measured on live runs only).
- Double payments, the kill switch and approvals (approval queue and payouts, Phases 8–10).
