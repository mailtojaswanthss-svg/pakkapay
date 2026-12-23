# The verifier (v2, Phase 5)

`src/invoiceguard/verifier/` is the "code checks" part of **AI proposes, code verifies, a human approves every payout**. The resolver (Phase 4) checks that a model's reply has the right *shape*. The verifier checks that its *content* agrees with the stored data. A proposal that fails any check goes to a person with every failed code. A proposal that passes is still not a payment: the policy, its bounds and a human approval come after. Demo, not tax advice.

## The checks

Each check is a small pure function in `verifier/checks.py`. `verify` runs the ones that apply to the proposed status and reports all of them, not just the first failure.

| Code | Fails when | Why it matters |
|---|---|---|
| `V_SCHEMA` | There is no valid proposal (bad JSON, refused, cut off, broken tool call) | Nothing to check, so a person decides |
| `V_UNKNOWN_ROW` | A row id, matched or quoted as evidence, is not one the model was shown, or doesn't exist | The model can't pull in rows from elsewhere |
| `V_ROW_USED` | A row is already matched in this batch, or is named twice | One 2B row can back only one invoice |
| `V_EVIDENCE` | A quoted value differs from the stored value, or no quote is about the matched rows | Catches made-up evidence |
| `V_GSTIN_CHECKSUM` | The invoice's or a row's GSTIN fails the check character | A GSTIN with a typo is not a real supplier |
| `V_GSTIN_VENDOR` | A GSTIN is not the vendor's | Money must go to the supplier who reported the tax |
| `V_TOTALS` | The rows don't support the status: amounts more than ₹10 apart, wrong row count, no real shortfall for `TAX_MISMATCH`, a credit note against another invoice | The arithmetic is code's job, not the model's |
| `V_RATE` | A row's tax is not the HSN rate in force on the invoice date | Uses `config/hsn_rates.csv` |
| `V_SPLIT` | IGST vs CGST + SGST doesn't fit the vendor's state and the place of supply | Inter-state supplies carry IGST only |
| `V_NUMBER` | A matched row has neither the invoice's number nor a likely typo of it. A typo must have the same date and be the only row that fits | See "What testing found" |
| `V_FACTS` | The facts behind the status are false: "matched" for a supplier who hasn't filed GSTR-3B, "not in 2B" when 2B has the number or a same-day lookalike, "duplicate" with no earlier booking or full payment, "wrong GSTIN" when it is valid and the vendor's, or any release while 2B has a credit note against the invoice | Without it, a well-formed but false status passes |
| `V_CONFIDENCE` | Confidence is below `verifier.min_confidence` | Last, and weakest: confidence is self-reported |

`CANNOT_DECIDE` runs no content checks: it goes to a person anyway.

`V_NUMBER` and `V_FACTS` are additions to PLAN.md's list (Part 4.5). Both came from testing.

**Settings** (`config/settings.yaml`, `verifier:`):
- `min_confidence: 0.9`, set on batch 2 by a rule written before any batch-2 reply existed (PLAN.md, Part 7). At 0.9 and above the model was right 7 of 7 times; at 0.7 and above, 8 of 9 (88.9%), just under the 90% the rule asks for. Nine proposals are very few, so this is a cautious choice, not a precise one.
- `lookalike_min_similarity: 0.6` is the same value as the rules baseline's typo rule, set on batches 1–2.
- The ₹10 amount tolerance and the 3-day date tolerance (for the parts of a split) are the matcher's.

## Where it runs

- **Arm 4** of the evaluation (`rules_llm_verified`, "InvoiceGuard") is arm 3 with every proposal checked first. It reuses arm 3's saved replies, so it makes no extra model calls, and the difference between the two arms is exactly what the verifier adds.
- **`invoiceguard pilot`** prints the verifier's verdict for each reply. `pilot --replay` re-runs the pilot from saved replies only: free, and no key needed.

"Already matched" means the rows the matcher settled, plus the rows of proposals the verifier accepted earlier in the batch (in invoice-id order).

## Measured

**On the 10 live Groq pilot replies** (`invoiceguard pilot --replay`, 12 Dec 2026): the 7 proposals passed every check, and they were the 7 right answers. The 2 broken replies failed `V_SCHEMA`; the 1 `CANNOT_DECIDE` went to a person. Ten replies show the checks run on real model output; they are not a rate.

**On the development batches** (1 and 2, 400 invoices; `tests/test_verifier_data.py`):

| Question | Result |
|---|---|
| Does the right answer, written as a proposal, pass? | 400 of 400 |
| Does any wrong status pass (each wrong status, with no rows and with the true rows)? | 0 of 5,018 |
| Does the wrong row with the right status pass (`MATCHED`, every other row of the supplier, worst case: that row is free)? | 0 of 2,268 (9 before 23 Dec 2026) |

The 9 wrong rows that used to pass were unbooked deliveries at the same price, a few days away. This page used to say no code could tell them from a typo. The date can. Two same-price deliveries on one day, with only one of them in 2B, would still pass; a person approves the payment either way.

These are development batches: the checks were written while looking at them. On the held-out batch, scored once on 23 Dec 2026, one wrong proposal passed every check: a look-alike bill at the same price. `V_NUMBER` now refuses it ([docs/evaluation.md](evaluation.md#final-test-batch-3-scored-once)).

## What testing found

1. **Wrong rows from contract vendors.** At first, 752 of the 2,268 wrong-row proposals passed. A contract vendor bills the same amount every time, so another delivery's row fits every amount check. `V_NUMBER` brought it to 133. Requiring a typo to be dated within 3 days didn't help, because contract numbers run in sequence a few days apart (`INV-0389`, `INV-0395`). The fix that worked was a fact from the books: if another invoice from this vendor is booked under the row's exact number, the row is that invoice's. That brought it to 9.
2. **"Not in 2B" for contract vendors.** The first lookalike rule for `NOT_IN_2B` refused 10 right answers, because other deliveries share the amount. Counting only unclaimed rows, with a similar number and the same date, refuses none.
3. **A row id that doesn't exist.** A unit test found that a made-up row id passed `V_UNKNOWN_ROW` if the caller listed it as shown. Rows are now checked against the batch too.

## Tests

- `tests/test_verifier.py`: one passing and one failing case per code, every evidence field and format, "every failed code is reported", and Hypothesis property tests: `V_UNKNOWN_ROW` passes exactly when every row was shown; `V_ROW_USED` never passes a claimed or repeated row; any wrong quoted amount is caught.
- `tests/test_verifier_data.py`: the three questions above, on batches 1 and 2.
- `tests/test_evaluation.py`: a fake "reckless" model that calls everything `MATCHED` at 0.99 confidence. Without the verifier (arm 3) it makes wrong payouts; with it (arm 4) it makes none, and arm 4 makes no extra model calls.
