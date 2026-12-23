# Evaluation report

> Written by `uv run invoiceguard evaluate`. Do not edit by hand. Synthetic data only; a demo, not tax advice.

**Draft: development batches 1, 2 only.** The held-out batch is not in this report. These are the batches the rules were written and tuned on, so high scores here are expected and prove little. The honest numbers come from the single held-out run (PLAN.md, Part 6).

## Run

| Item | Value |
|---|---|
| Batches | 1, 2 |
| Invoices scored per arm | 400 |
| Data seed | 2026 |
| Dataset manifest (sha256) | `8a7bc611401f9d89` |
| settings.yaml (sha256) | `ad04be9f1039747e` |
| Code commit | `9d44936+uncommitted` |

Rates show the share right, a Wilson 95% interval in brackets, and the counts.
Amounts are on proposals, before a person approves anything. Within ₹1 of the right amount counts as right.

## Headline

| Arm | Sent to a person | Escalations saved vs rules only | Wrong payouts (over-released) | Bound violations | Status right |
|---|---|---|---|---|---|
| Matcher alone (reference) | 62 | 27 more | 0 (₹0.00) | 0 | 90.8% [87.5-93.2] (363/400) |
| 1. Rules only (strong baseline) | 35 | (baseline) | 0 (₹0.00) | 0 | 97.5% [95.5-98.6] (390/400) |
| 3. Rules + LLM, no verifier | 43 | 8 more | 0 (₹0.00) | 0 | 95.0% [92.4-96.7] (380/400) |
| 4. Rules + LLM + verifier (InvoiceGuard) | 51 | 16 more | 0 (₹0.00) | 0 | 93.5% [90.6-95.5] (374/400) |
| 5. Strong rules + LLM + verifier (added 22 Dec 2026) | 33 | 2 fewer | 0 (₹0.00) | 0 | 98.0% [96.1-99.0] (392/400) |
| 2. LLM only, no verifier | not run: not selected for this run |  |  |  |  |

- **Escalations saved:** how many fewer invoices go to a person than with the rules alone. This is the model's job: rules already settle most invoices.
- **Wrong payouts:** invoices proposed for release above the right amount (by more than the tolerance). The target is zero.
- **Bound violations:** decisions that break a hard bound (B1–B5, B9, B10) after the policy, found by an independent re-check. Must be zero.

## Policy bounds

| Arm | Escalated by B3 (vendor cap) | B4 (batch cap) | B5 (low confidence) | B10 (hold overdue) | Violations left |
|---|---|---|---|---|---|
| Matcher alone (reference) | 0 | 0 | 0 | 0 | 0 |
| 1. Rules only (strong baseline) | 0 | 0 | 0 | 0 | 0 |
| 3. Rules + LLM, no verifier | 0 | 0 | 4 | 0 | 0 |
| 4. Rules + LLM + verifier (InvoiceGuard) | 0 | 0 | 0 | 0 | 0 |
| 5. Strong rules + LLM + verifier (added 22 Dec 2026) | 0 | 0 | 0 | 0 | 0 |

## Arms

| Arm | Status right | Action and amount right | Fuzzy cases right | Escalated | Over-released | GST wrongly held | Sent to a person needlessly |
|---|---|---|---|---|---|---|---|
| Matcher alone (reference) | 90.8% [87.5-93.2] (363/400) | 90.8% [87.5-93.2] (363/400) | 50.0% [35.2-64.8] (20/40) | 62 | ₹0.00 | ₹0.00 | ₹1,861,991.82 |
| 1. Rules only (strong baseline) | 97.5% [95.5-98.6] (390/400) | 97.5% [95.5-98.6] (390/400) | 100.0% [91.2-100.0] (40/40) | 35 | ₹0.00 | ₹0.00 | ₹506,329.93 |
| 3. Rules + LLM, no verifier | 95.0% [92.4-96.7] (380/400) | 95.0% [92.4-96.7] (380/400) | 72.5% [57.2-83.9] (29/40) | 43 | ₹0.00 | ₹5,672.03 | ₹991,539.41 |
| 4. Rules + LLM + verifier (InvoiceGuard) | 93.5% [90.6-95.5] (374/400) | 93.5% [90.6-95.5] (374/400) | 65.0% [49.5-77.9] (26/40) | 51 | ₹0.00 | ₹0.00 | ₹1,490,993.26 |
| 5. Strong rules + LLM + verifier (added 22 Dec 2026) | 98.0% [96.1-99.0] (392/400) | 98.0% [96.1-99.0] (392/400) | 100.0% [91.2-100.0] (40/40) | 33 | ₹0.00 | ₹0.00 | ₹402,678.73 |
| 2. LLM only, no verifier | not run: not selected for this run |  |  |  |  |  |  |

- **Over-released:** money proposed for release above the right amount (a paid duplicate, or GST that should have been held).
- **GST wrongly held:** GST held above the right hold.
- **Sent to a person needlessly:** the right release on invoices that were escalated although the right action was not ESCALATE. Safe, but slow.

## Money and exceptions

| Arm | ITC at risk found | Duplicates blocked | 2B-only rows |
|---|---|---|---|
| Matcher alone (reference) | ₹574,199.14 of ₹644,201.89 | 16 of 16 (₹1,177,818.52) | 6 of 6 found, 26 flagged |
| 1. Rules only (strong baseline) | ₹604,335.56 of ₹644,201.89 | 16 of 16 (₹1,177,818.52) | 6 of 6 found, 6 flagged |
| 3. Rules + LLM, no verifier | ₹608,710.92 of ₹644,201.89 | 16 of 16 (₹1,177,818.52) | 6 of 6 found, 17 flagged |
| 4. Rules + LLM + verifier (InvoiceGuard) | ₹601,602.88 of ₹644,201.89 | 16 of 16 (₹1,177,818.52) | 6 of 6 found, 20 flagged |
| 5. Strong rules + LLM + verifier (added 22 Dec 2026) | ₹609,518.12 of ₹644,201.89 | 16 of 16 (₹1,177,818.52) | 6 of 6 found, 6 flagged |

## Recall by case

| Case (recall) | Matcher alone (reference) | 1. Rules only (strong baseline) | 3. Rules + LLM, no verifier | 4. Rules + LLM + verifier (InvoiceGuard) | 5. Strong rules + LLM + verifier (added 22 Dec 2026) |
|---|---|---|---|---|---|
| clean | 100.0% [98.4-100.0] (240/240) | 100.0% [98.4-100.0] (240/240) | 100.0% [98.4-100.0] (240/240) | 100.0% [98.4-100.0] (240/240) | 100.0% [98.4-100.0] (240/240) |
| missing_2b | 46.9% [30.9-63.6] (15/32) | 68.8% [51.4-82.0] (22/32) | 71.9% [54.6-84.4] (23/32) | 62.5% [45.3-77.1] (20/32) | 75.0% [57.9-86.7] (24/32) |
| gstr1_not_3b | 100.0% [83.9-100.0] (20/20) | 100.0% [83.9-100.0] (20/20) | 100.0% [83.9-100.0] (20/20) | 100.0% [83.9-100.0] (20/20) | 100.0% [83.9-100.0] (20/20) |
| invoice_number_typo | 45.8% [27.9-64.9] (11/24) | 100.0% [86.2-100.0] (24/24) | 75.0% [55.1-88.0] (18/24) | 66.7% [46.7-82.0] (16/24) | 100.0% [86.2-100.0] (24/24) |
| rounding_gap | 100.0% [83.9-100.0] (20/20) | 100.0% [83.9-100.0] (20/20) | 100.0% [83.9-100.0] (20/20) | 100.0% [83.9-100.0] (20/20) | 100.0% [83.9-100.0] (20/20) |
| tax_mismatch | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) |
| duplicate | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) |
| wrong_gstin | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) |
| split_or_credit_note | 56.2% [33.2-76.9] (9/16) | 100.0% [80.6-100.0] (16/16) | 68.8% [44.4-85.8] (11/16) | 62.5% [38.6-81.5] (10/16) | 100.0% [80.6-100.0] (16/16) |
| *all seen forms* | 90.8% [87.5-93.2] (363/400) | 97.5% [95.5-98.6] (390/400) | 95.0% [92.4-96.7] (380/400) | 93.5% [90.6-95.5] (374/400) | 98.0% [96.1-99.0] (392/400) |
| *all unseen forms* | n/a (0 cases) | n/a (0 cases) | n/a (0 cases) | n/a (0 cases) | n/a (0 cases) |

## Precision by status given

| Status given (precision) | Matcher alone (reference) | 1. Rules only (strong baseline) | 3. Rules + LLM, no verifier | 4. Rules + LLM + verifier (InvoiceGuard) | 5. Strong rules + LLM + verifier (added 22 Dec 2026) |
|---|---|---|---|---|---|
| MATCHED | 100.0% [98.6-100.0] (271/271) | 100.0% [98.7-100.0] (291/291) | 100.0% [98.6-100.0] (280/280) | 100.0% [98.6-100.0] (277/277) | 100.0% [98.7-100.0] (291/291) |
| NOT_IN_2B | 100.0% [79.6-100.0] (15/15) | 100.0% [85.1-100.0] (22/22) | 92.0% [75.0-97.8] (23/25) | 100.0% [83.9-100.0] (20/20) | 100.0% [86.2-100.0] (24/24) |
| SUPPLIER_3B_NOT_FILED | 100.0% [83.9-100.0] (20/20) | 100.0% [83.9-100.0] (20/20) | 100.0% [83.9-100.0] (20/20) | 100.0% [83.9-100.0] (20/20) | 100.0% [83.9-100.0] (20/20) |
| TAX_MISMATCH | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) |
| DUPLICATE | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) |
| WRONG_GSTIN | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) |
| CREDIT_NOTE | 100.0% [70.1-100.0] (9/9) | 100.0% [70.1-100.0] (9/9) | 100.0% [70.1-100.0] (9/9) | 100.0% [70.1-100.0] (9/9) | 100.0% [70.1-100.0] (9/9) |
| UNRESOLVED | 0.0% [0.0-9.4] (0/37) | 0.0% [0.0-27.8] (0/10) | 0.0% [0.0-17.6] (0/18) | 0.0% [0.0-12.9] (0/26) | 0.0% [0.0-32.4] (0/8) |

## Model use and cost

| Arm | Invoices sent to the model | Replies | Tokens in / out | Cost when recorded | Tool calls | Replies rejected | Live API calls this run |
|---|---|---|---|---|---|---|---|
| 3. Rules + LLM, no verifier | 37 of 400 | 111 | 160,131 / 72,816 | $0.0000 | 74 (0 refused) | 11 | 0 |
| 4. Rules + LLM + verifier (InvoiceGuard) | 37 of 400 | 111 | 160,131 / 72,816 | $0.0000 | 74 (0 refused) | 11 | 0 |
| 5. Strong rules + LLM + verifier (added 22 Dec 2026) | 10 of 400 | 29 | 43,634 / 16,906 | $0.0000 | 19 (0 refused) | 2 | 0 |

Costs are worked out from the token counts saved with each reply and the prices in settings.yaml, so a replay reports what the replies cost when they were fetched.

## Verifier

4. Rules + LLM + verifier (InvoiceGuard): 37 proposals checked, 23 sent to a person.

| Check failed | Proposals |
|---|---|
| V_CONFIDENCE | 4 |
| V_EVIDENCE | 6 |
| V_FACTS | 2 |
| V_SCHEMA | 11 |
| V_TOTALS | 1 |
| V_UNKNOWN_ROW | 2 |

5. Strong rules + LLM + verifier (added 22 Dec 2026): 10 proposals checked, 5 sent to a person.

| Check failed | Proposals |
|---|---|
| V_CONFIDENCE | 2 |
| V_EVIDENCE | 1 |
| V_SCHEMA | 2 |

A proposal can fail several checks, so the counts can add up to more than the proposals sent to a person. Codes are explained in docs/verifier.md.

## Calibration: status right, by the model's own confidence

| Model's confidence | 3. Rules + LLM, no verifier | 4. Rules + LLM + verifier (InvoiceGuard) | 5. Strong rules + LLM + verifier (added 22 Dec 2026) |
|---|---|---|---|
| 0.9–1.0 | 89.5% [68.6-97.1] (17/19) | 57.9% [36.3-76.9] (11/19) | 66.7% [20.8-93.9] (2/3) |
| 0.7–0.9 | 0.0% [0.0-56.1] (0/3) | 0.0% [0.0-56.1] (0/3) | 0.0% [0.0-65.8] (0/2) |
| 0.5–0.7 | n/a (0 cases) | n/a (0 cases) | n/a (0 cases) |
| below 0.5 | 0.0% [0.0-49.0] (0/4) | 0.0% [0.0-49.0] (0/4) | 0.0% [0.0-56.1] (0/3) |

Self-reported confidence is not calibrated until this table says so (Part 0, #11). Any threshold is set on batch 2 only.

## Confusion matrix: rules only

| Right ↓ / given → | MATCHED | NOT_IN_2B | 3B_NOT_FILED | TAX_MISMATCH | DUPLICATE | WRONG_GSTIN | CREDIT_NOTE | UNRESOLVED |
|---|---|---|---|---|---|---|---|---|
| MATCHED | 291 | · | · | · | · | · | · | · |
| NOT_IN_2B | · | 22 | · | · | · | · | · | 10 |
| 3B_NOT_FILED | · | · | 20 | · | · | · | · | · |
| TAX_MISMATCH | · | · | · | 16 | · | · | · | · |
| DUPLICATE | · | · | · | · | 16 | · | · | · |
| WRONG_GSTIN | · | · | · | · | · | 16 | · | · |
| CREDIT_NOTE | · | · | · | · | · | · | 9 | · |

## Exceptions: rules only

| Invoice | Status given | Why | Right status |
|---|---|---|---|
| b1-i0003 | UNRESOLVED | matcher: NUMBER_NOT_FOUND | NOT_IN_2B |
| b1-i0007 | UNRESOLVED | matcher: NUMBER_NOT_FOUND | NOT_IN_2B |
| b1-i0019 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b1-i0021 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b1-i0043 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b1-i0052 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b1-i0054 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b1-i0065 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b1-i0073 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b1-i0087 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b1-i0134 | UNRESOLVED | matcher: NUMBER_NOT_FOUND | NOT_IN_2B |
| b1-i0145 | UNRESOLVED | matcher: NUMBER_NOT_FOUND | NOT_IN_2B |
| b1-i0155 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b1-i0161 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b1-i0174 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b1-i0176 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b1-i0199 | UNRESOLVED | matcher: NUMBER_NOT_FOUND | NOT_IN_2B |
| b2-i0012 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b2-i0040 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b2-i0042 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b2-i0046 | UNRESOLVED | matcher: NUMBER_NOT_FOUND | NOT_IN_2B |
| b2-i0052 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b2-i0074 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b2-i0080 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b2-i0082 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b2-i0100 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b2-i0104 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b2-i0115 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b2-i0122 | UNRESOLVED | matcher: NUMBER_NOT_FOUND | NOT_IN_2B |
| b2-i0127 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b2-i0129 | UNRESOLVED | matcher: NUMBER_NOT_FOUND | NOT_IN_2B |
| b2-i0175 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b2-i0183 | UNRESOLVED | matcher: NUMBER_NOT_FOUND | NOT_IN_2B |
| b2-i0187 | UNRESOLVED | matcher: NUMBER_NOT_FOUND | NOT_IN_2B |
| b2-i0197 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |

## Confusion matrix: strong rules + llm + verifier

| Right ↓ / given → | MATCHED | NOT_IN_2B | 3B_NOT_FILED | TAX_MISMATCH | DUPLICATE | WRONG_GSTIN | CREDIT_NOTE | UNRESOLVED |
|---|---|---|---|---|---|---|---|---|
| MATCHED | 291 | · | · | · | · | · | · | · |
| NOT_IN_2B | · | 24 | · | · | · | · | · | 8 |
| 3B_NOT_FILED | · | · | 20 | · | · | · | · | · |
| TAX_MISMATCH | · | · | · | 16 | · | · | · | · |
| DUPLICATE | · | · | · | · | 16 | · | · | · |
| WRONG_GSTIN | · | · | · | · | · | 16 | · | · |
| CREDIT_NOTE | · | · | · | · | · | · | 9 | · |

## Exceptions: strong rules + llm + verifier

| Invoice | Status given | Why | Right status |
|---|---|---|---|
| b1-i0003 | UNRESOLVED | verifier: V_SCHEMA | NOT_IN_2B |
| b1-i0007 | UNRESOLVED | verifier: V_CONFIDENCE | NOT_IN_2B |
| b1-i0019 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b1-i0021 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b1-i0043 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b1-i0052 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b1-i0054 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b1-i0065 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b1-i0073 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b1-i0087 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b1-i0134 | UNRESOLVED | verifier: V_EVIDENCE | NOT_IN_2B |
| b1-i0155 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b1-i0161 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b1-i0174 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b1-i0176 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b1-i0199 | UNRESOLVED | model: AMBIGUOUS (confidence 0.40) | NOT_IN_2B |
| b2-i0012 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b2-i0040 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b2-i0042 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b2-i0046 | UNRESOLVED | model: AMBIGUOUS (confidence 0.40) | NOT_IN_2B |
| b2-i0052 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b2-i0074 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b2-i0080 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b2-i0082 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b2-i0100 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b2-i0104 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b2-i0115 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b2-i0122 | UNRESOLVED | model: AMBIGUOUS (confidence 0.40) | NOT_IN_2B |
| b2-i0127 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b2-i0175 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b2-i0183 | UNRESOLVED | verifier: V_SCHEMA | NOT_IN_2B |
| b2-i0187 | UNRESOLVED | verifier: V_CONFIDENCE | NOT_IN_2B |
| b2-i0197 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |

## Confusion matrix: rules + llm + verifier

| Right ↓ / given → | MATCHED | NOT_IN_2B | 3B_NOT_FILED | TAX_MISMATCH | DUPLICATE | WRONG_GSTIN | CREDIT_NOTE | UNRESOLVED |
|---|---|---|---|---|---|---|---|---|
| MATCHED | 277 | · | · | · | · | · | · | 14 |
| NOT_IN_2B | · | 20 | · | · | · | · | · | 12 |
| 3B_NOT_FILED | · | · | 20 | · | · | · | · | · |
| TAX_MISMATCH | · | · | · | 16 | · | · | · | · |
| DUPLICATE | · | · | · | · | 16 | · | · | · |
| WRONG_GSTIN | · | · | · | · | · | 16 | · | · |
| CREDIT_NOTE | · | · | · | · | · | · | 9 | · |

## Exceptions: rules + llm + verifier

| Invoice | Status given | Why | Right status |
|---|---|---|---|
| b1-i0003 | UNRESOLVED | verifier: V_SCHEMA | NOT_IN_2B |
| b1-i0007 | UNRESOLVED | verifier: V_CONFIDENCE | NOT_IN_2B |
| b1-i0019 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b1-i0021 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b1-i0034 | UNRESOLVED | verifier: V_EVIDENCE | MATCHED |
| b1-i0039 | UNRESOLVED | verifier: V_SCHEMA | MATCHED |
| b1-i0043 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b1-i0052 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b1-i0054 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b1-i0065 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b1-i0072 | UNRESOLVED | verifier: V_SCHEMA | MATCHED |
| b1-i0073 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b1-i0081 | UNRESOLVED | verifier: V_SCHEMA | MATCHED |
| b1-i0087 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b1-i0127 | UNRESOLVED | verifier: V_FACTS | MATCHED |
| b1-i0129 | UNRESOLVED | verifier: V_CONFIDENCE | NOT_IN_2B |
| b1-i0134 | UNRESOLVED | verifier: V_EVIDENCE | NOT_IN_2B |
| b1-i0138 | UNRESOLVED | verifier: V_UNKNOWN_ROW, V_EVIDENCE | MATCHED |
| b1-i0155 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b1-i0161 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b1-i0167 | UNRESOLVED | verifier: V_UNKNOWN_ROW, V_EVIDENCE | MATCHED |
| b1-i0174 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b1-i0176 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b1-i0181 | UNRESOLVED | verifier: V_FACTS | MATCHED |
| b1-i0199 | UNRESOLVED | model: AMBIGUOUS (confidence 0.40) | NOT_IN_2B |
| b2-i0008 | UNRESOLVED | verifier: V_SCHEMA | MATCHED |
| b2-i0009 | UNRESOLVED | verifier: V_TOTALS, V_CONFIDENCE | MATCHED |
| b2-i0012 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b2-i0023 | UNRESOLVED | verifier: V_SCHEMA | MATCHED |
| b2-i0040 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b2-i0042 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b2-i0046 | UNRESOLVED | model: AMBIGUOUS (confidence 0.40) | NOT_IN_2B |
| b2-i0052 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b2-i0073 | UNRESOLVED | verifier: V_EVIDENCE | NOT_IN_2B |
| b2-i0074 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b2-i0080 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b2-i0082 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b2-i0100 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b2-i0104 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b2-i0114 | UNRESOLVED | verifier: V_EVIDENCE | NOT_IN_2B |
| b2-i0115 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b2-i0122 | UNRESOLVED | model: AMBIGUOUS (confidence 0.40) | NOT_IN_2B |
| b2-i0127 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b2-i0145 | UNRESOLVED | verifier: V_SCHEMA | NOT_IN_2B |
| b2-i0147 | UNRESOLVED | verifier: V_SCHEMA | MATCHED |
| b2-i0175 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b2-i0177 | UNRESOLVED | verifier: V_SCHEMA | MATCHED |
| b2-i0178 | UNRESOLVED | verifier: V_SCHEMA | MATCHED |
| b2-i0183 | UNRESOLVED | verifier: V_SCHEMA | NOT_IN_2B |
| b2-i0187 | UNRESOLVED | verifier: V_CONFIDENCE | NOT_IN_2B |
| b2-i0197 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |

## Confusion matrix: rules + llm, no verifier

| Right ↓ / given → | MATCHED | NOT_IN_2B | 3B_NOT_FILED | TAX_MISMATCH | DUPLICATE | WRONG_GSTIN | CREDIT_NOTE | UNRESOLVED |
|---|---|---|---|---|---|---|---|---|
| MATCHED | 280 | 2 | · | · | · | · | · | 9 |
| NOT_IN_2B | · | 23 | · | · | · | · | · | 9 |
| 3B_NOT_FILED | · | · | 20 | · | · | · | · | · |
| TAX_MISMATCH | · | · | · | 16 | · | · | · | · |
| DUPLICATE | · | · | · | · | 16 | · | · | · |
| WRONG_GSTIN | · | · | · | · | · | 16 | · | · |
| CREDIT_NOTE | · | · | · | · | · | · | 9 | · |

## Exceptions: rules + llm, no verifier

| Invoice | Status given | Why | Right status |
|---|---|---|---|
| b1-i0003 | UNRESOLVED | model reply rejected: schema: 2 error(s) | NOT_IN_2B |
| b1-i0007 | UNRESOLVED | model: NO_ROW_FOUND (confidence 0.80); B5: model confidence 0.80 below 0.90 | NOT_IN_2B |
| b1-i0019 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b1-i0021 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b1-i0039 | UNRESOLVED | model reply rejected: schema: 2 error(s) | MATCHED |
| b1-i0043 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b1-i0052 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b1-i0054 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b1-i0065 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b1-i0072 | UNRESOLVED | model reply rejected: schema: 2 error(s) | MATCHED |
| b1-i0073 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b1-i0081 | UNRESOLVED | model reply rejected: schema: 3 error(s) | MATCHED |
| b1-i0087 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b1-i0129 | UNRESOLVED | model: NO_ROW_FOUND (confidence 0.20); B5: model confidence 0.20 below 0.90 | NOT_IN_2B |
| b1-i0155 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b1-i0161 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b1-i0174 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b1-i0176 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b1-i0199 | UNRESOLVED | model: AMBIGUOUS (confidence 0.40) | NOT_IN_2B |
| b2-i0008 | UNRESOLVED | model reply rejected: schema: 2 error(s) | MATCHED |
| b2-i0009 | UNRESOLVED | model: TAX_SHORT_IN_2B (confidence 0.85); B5: model confidence 0.85 below 0.90 | MATCHED |
| b2-i0012 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b2-i0023 | UNRESOLVED | model reply rejected: schema: 2 error(s) | MATCHED |
| b2-i0040 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b2-i0042 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b2-i0046 | UNRESOLVED | model: AMBIGUOUS (confidence 0.40) | NOT_IN_2B |
| b2-i0052 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b2-i0074 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b2-i0080 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b2-i0082 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b2-i0100 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b2-i0104 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b2-i0115 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b2-i0122 | UNRESOLVED | model: AMBIGUOUS (confidence 0.40) | NOT_IN_2B |
| b2-i0127 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b2-i0145 | UNRESOLVED | model reply rejected: schema: 1 error(s) | NOT_IN_2B |
| b2-i0147 | UNRESOLVED | model reply rejected: schema: 2 error(s) | MATCHED |
| b2-i0175 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b2-i0177 | UNRESOLVED | model reply rejected: schema: 2 error(s) | MATCHED |
| b2-i0178 | UNRESOLVED | model reply rejected: reply cut off (max_tokens) | MATCHED |
| b2-i0183 | UNRESOLVED | model reply rejected: schema: 4 error(s) | NOT_IN_2B |
| b2-i0187 | UNRESOLVED | model: NO_ROW_FOUND (confidence 0.80); B5: model confidence 0.80 below 0.90 | NOT_IN_2B |
| b2-i0197 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |

## Hypotheses (PLAN.md, Part 6)

E1 to E3 compare arm 4 with arms 1 to 3. They are judged once, on the held-out batch (Phase 11), and only when every arm ran on the whole batch. E4 (zero bound violations and double payments) is half measured: bound violations are in the headline; double payments wait for the payouts (Phases 9–10).

## Not measured yet

- Throughput and latency (a replay from the cache takes no model time, so they are measured on live runs only).
- Double payments, the kill switch and approvals (approval queue and payouts, Phases 8–10).
