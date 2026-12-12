# Evaluation report

> Written by `uv run invoiceguard evaluate`. Do not edit by hand. Synthetic data only; a demo, not tax advice.

**Draft: development batches 1, 2 only.** The held-out batch has not been run. These are the batches the rules were written and tuned on, so high scores here are expected and prove little. The honest numbers come from the single held-out run (PLAN.md, Part 6).

## Run

| Item | Value |
|---|---|
| Batches | 1, 2 |
| Invoices scored per arm | 400 |
| Data seed | 2026 |
| Dataset manifest (sha256) | `8a7bc611401f9d89` |
| settings.yaml (sha256) | `c228e9ff6041f6cd` |
| Code commit | `3821943+uncommitted` |

Rates show the share right, a Wilson 95% interval in brackets, and the counts.
Amounts are on proposals, before a person approves anything. Within ₹1 of the right amount counts as right.

## Headline

| Arm | Sent to a person | Escalations saved vs rules only | Wrong payouts (over-released) | Bound violations | Status right |
|---|---|---|---|---|---|
| Matcher alone (reference) | 62 | 27 more | 0 (₹0.00) | 0 | 90.8% [87.5-93.2] (363/400) |
| 1. Rules only (strong baseline) | 35 | (baseline) | 0 (₹0.00) | 0 | 97.5% [95.5-98.6] (390/400) |
| 2. LLM only, no verifier | not run: batch 1: no saved reply for b1-i0003 (key 70dc6cd29915) |  |  |  |  |
| 3. Rules + LLM, no verifier | not run: batch 1: no saved reply for b1-i0003 (key 9407717f15d6) |  |  |  |  |
| 4. Rules + LLM + verifier (InvoiceGuard) | not run: batch 1: no saved reply for b1-i0003 (key 9407717f15d6) |  |  |  |  |

- **Escalations saved:** how many fewer invoices go to a person than with the rules alone. This is the model's job: rules already settle most invoices.
- **Wrong payouts:** invoices proposed for release above the right amount (by more than the tolerance). The target is zero.
- **Bound violations:** decisions that break a hard bound (B1–B5, B9, B10) after the policy, found by an independent re-check. Must be zero.

## Policy bounds

| Arm | Escalated by B3 (vendor cap) | B4 (batch cap) | B5 (low confidence) | B10 (hold overdue) | Violations left |
|---|---|---|---|---|---|
| Matcher alone (reference) | 0 | 0 | 0 | 0 | 0 |
| 1. Rules only (strong baseline) | 0 | 0 | 0 | 0 | 0 |

## Arms

| Arm | Status right | Action and amount right | Fuzzy cases right | Escalated | Over-released | GST wrongly held | Sent to a person needlessly |
|---|---|---|---|---|---|---|---|
| Matcher alone (reference) | 90.8% [87.5-93.2] (363/400) | 90.8% [87.5-93.2] (363/400) | 50.0% [35.2-64.8] (20/40) | 62 | ₹0.00 | ₹0.00 | ₹1,861,991.82 |
| 1. Rules only (strong baseline) | 97.5% [95.5-98.6] (390/400) | 97.5% [95.5-98.6] (390/400) | 100.0% [91.2-100.0] (40/40) | 35 | ₹0.00 | ₹0.00 | ₹506,329.93 |
| 2. LLM only, no verifier | not run: batch 1: no saved reply for b1-i0003 (key 70dc6cd29915) |  |  |  |  |  |  |
| 3. Rules + LLM, no verifier | not run: batch 1: no saved reply for b1-i0003 (key 9407717f15d6) |  |  |  |  |  |  |
| 4. Rules + LLM + verifier (InvoiceGuard) | not run: batch 1: no saved reply for b1-i0003 (key 9407717f15d6) |  |  |  |  |  |  |

- **Over-released:** money proposed for release above the right amount (a paid duplicate, or GST that should have been held).
- **GST wrongly held:** GST held above the right hold.
- **Sent to a person needlessly:** the right release on invoices that were escalated although the right action was not ESCALATE. Safe, but slow.

## Money and exceptions

| Arm | ITC at risk found | Duplicates blocked | 2B-only rows |
|---|---|---|---|
| Matcher alone (reference) | ₹574,199.14 of ₹644,201.89 | 16 of 16 (₹1,177,818.52) | 6 of 6 found, 26 flagged |
| 1. Rules only (strong baseline) | ₹604,335.56 of ₹644,201.89 | 16 of 16 (₹1,177,818.52) | 6 of 6 found, 6 flagged |

## Recall by case

| Case (recall) | Matcher alone (reference) | 1. Rules only (strong baseline) |
|---|---|---|
| clean | 100.0% [98.4-100.0] (240/240) | 100.0% [98.4-100.0] (240/240) |
| missing_2b | 46.9% [30.9-63.6] (15/32) | 68.8% [51.4-82.0] (22/32) |
| gstr1_not_3b | 100.0% [83.9-100.0] (20/20) | 100.0% [83.9-100.0] (20/20) |
| invoice_number_typo | 45.8% [27.9-64.9] (11/24) | 100.0% [86.2-100.0] (24/24) |
| rounding_gap | 100.0% [83.9-100.0] (20/20) | 100.0% [83.9-100.0] (20/20) |
| tax_mismatch | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) |
| duplicate | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) |
| wrong_gstin | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) |
| split_or_credit_note | 56.2% [33.2-76.9] (9/16) | 100.0% [80.6-100.0] (16/16) |
| *all seen forms* | 90.8% [87.5-93.2] (363/400) | 97.5% [95.5-98.6] (390/400) |
| *all unseen forms* | n/a (0 cases) | n/a (0 cases) |

## Precision by status given

| Status given (precision) | Matcher alone (reference) | 1. Rules only (strong baseline) |
|---|---|---|
| MATCHED | 100.0% [98.6-100.0] (271/271) | 100.0% [98.7-100.0] (291/291) |
| NOT_IN_2B | 100.0% [79.6-100.0] (15/15) | 100.0% [85.1-100.0] (22/22) |
| SUPPLIER_3B_NOT_FILED | 100.0% [83.9-100.0] (20/20) | 100.0% [83.9-100.0] (20/20) |
| TAX_MISMATCH | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) |
| DUPLICATE | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) |
| WRONG_GSTIN | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) |
| CREDIT_NOTE | 100.0% [70.1-100.0] (9/9) | 100.0% [70.1-100.0] (9/9) |
| UNRESOLVED | 0.0% [0.0-9.4] (0/37) | 0.0% [0.0-27.8] (0/10) |

## Model use and cost

No model arm was scored in this run.

Costs are worked out from the token counts saved with each reply and the prices in settings.yaml, so a replay reports what the replies cost when they were fetched.

## Verifier

The verifier checked no proposal in this run.

A proposal can fail several checks, so the counts can add up to more than the proposals sent to a person. Codes are explained in docs/verifier.md.

## Calibration: status right, by the model's own confidence

No model arm was scored in this run.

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

## Hypotheses (PLAN.md, Part 6)

E1 to E3 compare arm 4 with arms 1 to 3. They are judged once, on the held-out batch (Phase 11), and only when every arm ran on the whole batch. E4 (zero bound violations and double payments) is half measured: bound violations are in the headline; double payments wait for the payouts (Phases 9–10).

## Not measured yet

- Throughput and latency (a replay from the cache takes no model time, so they are measured on live runs only).
- Double payments, the kill switch and approvals (approval queue and payouts, Phases 8–10).
