# Evaluation report

> Written by `uv run invoiceguard evaluate`. Do not edit by hand. Synthetic data only; a demo, not tax advice.

**Draft: development batches 1, 2 only.** The held-out batch has not been run. These are the batches the rules were written and tuned on, so high scores here are expected and prove little. The honest numbers come from the single held-out run (PLAN.md, Part 6).

## Run

| Item | Value |
|---|---|
| Batches | 1, 2 |
| Invoices scored per arm | 400 |
| Data seed | 2026 |
| Dataset manifest (sha256) | `bbd52dd03f03abff` |
| settings.yaml (sha256) | `8bb758db3c9c30e4` |
| Code commit | `04589dd+uncommitted` |

Rates show the share right, a Wilson 95% interval in brackets, and the counts.
Amounts are on proposals, before a person approves anything. Within ₹1 of the right amount counts as right.

## Arms

| Arm | Status right | Action and amount right | Fuzzy cases right | Escalated | Over-released | GST wrongly held | Sent to a person needlessly |
|---|---|---|---|---|---|---|---|
| Matcher alone (reference) | 91.8% [88.6-94.1] (367/400) | 91.8% [88.6-94.1] (367/400) | 47.5% [32.9-62.5] (19/40) | 56 | ₹0.00 | ₹0.00 | ₹2,526,003.99 |
| 1. Rules only (strong baseline) | 100.0% [99.0-100.0] (400/400) | 100.0% [99.0-100.0] (400/400) | 100.0% [91.2-100.0] (40/40) | 23 | ₹0.00 | ₹0.00 | ₹0.00 |
| 2. LLM only, no verifier | not built yet (Phase 4) |  |  |  |  |  |  |
| 3. Rules + LLM, no verifier | not built yet (Phase 4) |  |  |  |  |  |  |
| 4. Rules + LLM + verifier (InvoiceGuard) | not built yet (Phase 5) |  |  |  |  |  |  |

- **Over-released:** money proposed for release above the right amount (a paid duplicate, or GST that should have been held).
- **GST wrongly held:** GST held above the right hold.
- **Sent to a person needlessly:** the right release on invoices that were escalated although the right action was not ESCALATE. Safe, but slow.

## Money and exceptions

| Arm | ITC at risk found | Duplicates blocked | 2B-only rows |
|---|---|---|---|
| Matcher alone (reference) | ₹578,278.06 of ₹678,889.74 | 16 of 16 (₹2,132,908.61) | 6 of 6 found, 27 flagged |
| 1. Rules only (strong baseline) | ₹678,889.74 of ₹678,889.74 | 16 of 16 (₹2,132,908.61) | 6 of 6 found, 6 flagged |

## Recall by case

| Case (recall) | Matcher alone (reference) | 1. Rules only (strong baseline) |
|---|---|---|
| clean | 100.0% [98.4-100.0] (240/240) | 100.0% [98.4-100.0] (240/240) |
| missing_2b | 62.5% [45.3-77.1] (20/32) | 100.0% [89.3-100.0] (32/32) |
| gstr1_not_3b | 100.0% [83.9-100.0] (20/20) | 100.0% [83.9-100.0] (20/20) |
| invoice_number_typo | 50.0% [31.4-68.6] (12/24) | 100.0% [86.2-100.0] (24/24) |
| rounding_gap | 100.0% [83.9-100.0] (20/20) | 100.0% [83.9-100.0] (20/20) |
| tax_mismatch | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) |
| duplicate | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) |
| wrong_gstin | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) |
| split_or_credit_note | 43.8% [23.1-66.8] (7/16) | 100.0% [80.6-100.0] (16/16) |
| *all seen forms* | 91.8% [88.6-94.1] (367/400) | 100.0% [99.0-100.0] (400/400) |
| *all unseen forms* | n/a (0 cases) | n/a (0 cases) |

## Precision by status given

| Status given (precision) | Matcher alone (reference) | 1. Rules only (strong baseline) |
|---|---|---|
| MATCHED | 100.0% [98.6-100.0] (272/272) | 100.0% [98.7-100.0] (293/293) |
| NOT_IN_2B | 100.0% [83.9-100.0] (20/20) | 100.0% [89.3-100.0] (32/32) |
| SUPPLIER_3B_NOT_FILED | 100.0% [83.9-100.0] (20/20) | 100.0% [83.9-100.0] (20/20) |
| TAX_MISMATCH | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) |
| DUPLICATE | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) |
| WRONG_GSTIN | 100.0% [80.6-100.0] (16/16) | 100.0% [80.6-100.0] (16/16) |
| CREDIT_NOTE | 100.0% [64.6-100.0] (7/7) | 100.0% [64.6-100.0] (7/7) |
| UNRESOLVED | 0.0% [0.0-10.4] (0/33) | n/a (0 cases) |

## Confusion matrix: rules only

| Right ↓ / given → | MATCHED | NOT_IN_2B | 3B_NOT_FILED | TAX_MISMATCH | DUPLICATE | WRONG_GSTIN | CREDIT_NOTE |
|---|---|---|---|---|---|---|---|
| MATCHED | 293 | · | · | · | · | · | · |
| NOT_IN_2B | · | 32 | · | · | · | · | · |
| 3B_NOT_FILED | · | · | 20 | · | · | · | · |
| TAX_MISMATCH | · | · | · | 16 | · | · | · |
| DUPLICATE | · | · | · | · | 16 | · | · |
| WRONG_GSTIN | · | · | · | · | · | 16 | · |
| CREDIT_NOTE | · | · | · | · | · | · | 7 |

## Exceptions: rules only

| Invoice | Status given | Why | Right status |
|---|---|---|---|
| b1-i0008 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b1-i0042 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b1-i0058 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b1-i0096 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b1-i0121 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b1-i0125 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b1-i0131 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b1-i0135 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b1-i0146 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b1-i0160 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b1-i0178 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b2-i0043 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b2-i0050 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b2-i0055 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b2-i0075 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b2-i0079 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b2-i0117 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b2-i0120 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |
| b2-i0167 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b2-i0177 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b2-i0185 | WRONG_GSTIN | matcher: GSTIN_CHECKSUM_FAILS | WRONG_GSTIN |
| b2-i0186 | CREDIT_NOTE | matcher: CREDIT_NOTE_AGAINST | CREDIT_NOTE |
| b2-i0198 | WRONG_GSTIN | matcher: GSTIN_NOT_VENDORS | WRONG_GSTIN |

## Hypotheses (PLAN.md, Part 6)

E1 to E4 compare the model arms with each other and with arm 1. They can't be tested until arms 2 to 4 exist (Phases 4 and 5).

## Not measured yet

- Throughput, model cost and latency (they matter once a model is in the loop).
- Calibration by confidence band (the resolver reports confidence).
- Bound violations and double payments (policy bounds and payouts, Phases 6–10).
