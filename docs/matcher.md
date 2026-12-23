# The deterministic matcher (v2)

`src/invoiceguard/matcher/` compares one batch's purchase register (what the books say is owed) with its GSTR-2B (what suppliers reported to GSTN). It settles everything plain rules can settle, explains each decision with reason codes, and marks the rest `UNRESOLVED` for the resolver (Phase 4). It never guesses: every status other than `UNRESOLVED` is a claim the tests check against the right answers. Demo, not tax advice.

```bash
uv run invoiceguard match --batch 1   # status counts for a development batch
uv run invoiceguard match --batch 3   # refused: batch 3 is held out
```

The command refuses the held-out batch unless `--final` is given. That flag is for the single final evaluation run (Phase 11).

## The key: a normalised invoice number

`normalise_invoice_number` (in `domain.py`) upper-cases the number, drops leading zeros from each run of digits, then removes everything that isn't a letter or a digit:

| Books | GSTR-2B | Both become |
|---|---|---|
| `inv/0042` | `INV-042` | `INV42` |
| `GT/26-27/007` | `gt-26-27-7` | `GT26277` |

Zeros go **before** separators, so `27/007` stays two numbers (`27`, `7`) rather than becoming `27007`. The data generator uses the same function to decide which typos count as "a rule can undo this". The labels and the matcher can't drift apart.

A letter O for a zero, a dropped digit or swapped digits are **not** undone. Those are real ambiguity, and they go to the resolver.

## Order of checks (the first that applies wins)

| Step | Check | Status | Reason code |
|---|---|---|---|
| 1 | Same vendor and number booked earlier in the batch | `DUPLICATE` | `DUPLICATE_IN_BOOKS` |
| 1 | Earlier payouts already cover the whole total | `DUPLICATE` | `ALREADY_PAID` |
| 1 | GSTIN fails the mod-36 checksum | `WRONG_GSTIN` | `GSTIN_CHECKSUM_FAILS` |
| 1 | Valid GSTIN, but not the one in the vendor master | `WRONG_GSTIN` | `GSTIN_NOT_VENDORS` |
| 2 | A credit note in 2B points at this invoice | `CREDIT_NOTE` | `CREDIT_NOTE_AGAINST`, plus any other problem |
| 2 | No row with this number and nothing unclaimed from this supplier | `NOT_IN_2B` | `NO_ROW_FOR_SUPPLIER` |
| 2 | No single row with this number, but the supplier has unclaimed rows | `UNRESOLVED` | `NUMBER_NOT_FOUND` |
| 3 | Dates more than 3 days apart | `UNRESOLVED` | `DATE_DIFFERS` |
| 3 | Taxable value more than ₹10 apart | `UNRESOLVED` | `TAXABLE_DIFFERS` |
| 3 | More tax in 2B than on the invoice | `UNRESOLVED` | `TAX_HIGHER_IN_2B` |
| 3 | IGST within one state, or CGST/SGST between states | `UNRESOLVED` | `TAX_HEADS_WRONG` |
| 4 | Supplier hasn't filed GSTR-3B by the run date | `SUPPLIER_3B_NOT_FILED` | `GSTR3B_NOT_FILED` |
| 5 | 2B shows more than ₹10 less tax | `TAX_MISMATCH` | `TAX_SHORT_IN_2B` |
| 6 | Everything agrees (within tolerance) | `MATCHED` | `EXACT`, or `NUMBER_NORMALISED` / `WITHIN_TOLERANCE` |

The tolerances and the number of candidates live in `config/settings.yaml` under `matcher:`.

## Why it is built this way

- **GSTR-3B comes before a tax shortfall.** If the supplier hasn't filed 3B, all of the GST is at risk, not only the missing part, so it is the more serious finding.
- **Two passes.** Pass 1 lets every exact or normalised match claim its row. Only then are leftovers judged. Otherwise an invoice with a typo could be judged before the invoice that really owns a row, and the answer would depend on file order.
- **Every row is claimed at most once.** A wrong-GSTIN invoice still claims its vendor's row, so that row isn't reported as "uploaded but never booked".
- **No amount-only matching.** If the numbers differ, the matcher doesn't pair rows by amount alone. Two invoices from one supplier can share an amount. That judgement goes to the resolver, with evidence.
- **Pure and order-independent.** `match_batch` reads its input and writes nothing. Invoices are processed in id order and rows in row-id order. A property test shuffles both files and checks that the result is identical.

## What the resolver gets

Every `UNRESOLVED` result carries:
- the row it already pinned, if any (`row_ids`);
- the 2B-minus-books gaps;
- up to 5 candidate rows from the same supplier.

Candidates are ranked by:
1. matching amounts;
2. how similar the normalised numbers are;
3. the date gap.

The resolver will only be allowed to pick from these.

## Measured on the development batches (seed 2026)

These numbers are for the dataset with contract vendors ([docs/data.md](data.md)).

Batch 3 was run once, for the final test: [docs/evaluation.md](evaluation.md#final-test-batch-3-scored-once).

| | Batch 1 | Batch 2 |
|---|---|---|
| Invoices | 200 | 200 |
| Decided by rules | 181 | 182 |
| Wrong decided status, or wrong 2B rows | 0 | 0 |
| `UNRESOLVED` | 19 | 18 |
| …with true rows, all of them reachable (pinned row or candidates) | 12 of 12 | 8 of 8 |
| 2B rows no invoice claimed | 15 | 11 |

The unresolved invoices:

| | Batch 1 | Batch 2 |
|---|---|---|
| Missing from 2B, but the supplier has other unclaimed rows | 7 | 10 |
| Split into two rows | 4 | 3 |
| Letter for a digit | 4 | 2 |
| Dropped digit | 4 | 3 |

For typos, the right row ranks first among the candidates every time (8 of 8 in batch 1, 5 of 5 in batch 2). For a split, the first part keeps the invoice's number and is pinned; the second part is among the candidates.

**What these numbers don't show:**
- Zero errors on batches 1–2 is expected, not impressive. The rules and the generator were written side by side, and these batches are the development set.
- The honest test is batch 3, which contains forms of each case the matcher has never seen.
- In the evaluation, `UNRESOLVED` is escalated in the "matcher alone" row. The rules-only baseline adds deterministic fallbacks on top ([docs/evaluation.md](evaluation.md)).

## Tests

`tests/test_matcher.py` covers:
- one hand-built case per rule and per boundary, including the tolerance edge and 3B beating a tax shortfall;
- the two-pass ordering;
- candidate ranking and the top-k limit;
- the order-independence property test;
- a row-accounting check: every row is claimed once or listed as unclaimed;
- the development-batch check above.

`tests/test_domain.py` covers the number normaliser.

## Fixed after the final test: credit notes come first

Until 23 Dec 2026 the matcher looked for a credit note last. An invoice with a credit note *and* an unfiled GSTR-3B (or a tax shortfall) had its GST held but its goods value released in full, without taking off the note. An invoice missing from 2B, or matched by the typo fallback, had the same gap. It was found after the settings were frozen, so it was left until the final test was scored.

Now a credit note is looked for first, and a person sees every other problem beside it. No score changed, because no invoice in the three batches has both. `check-books` was never affected: it sets aside every invoice that has a credit note.
