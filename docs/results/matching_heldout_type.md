# Rules + matching results (heldout_type split, true fields)

Commit `6830c8e` · data `data/synthetic/full` · 95% Wilson intervals in brackets.
**Development numbers: the GST config has 2 unverified part(s), so these results are not for publication** (`invoiceguard doctor` lists them).

Exact rules, PO match, bank reconciliation and supplier history, run on the ground-truth fields of every invoice in arrival order. This measures the checks themselves, without OCR errors.

## Matching

| Measure | Result |
|---|---|
| Invoices scored | 143 |
| Right PO found, top 1 (G4 ≥ 95%) | 100.0% [97.4-100.0] |
| Paid invoices: exactly the right bank payments | 100.0% [96.9-100.0] |
| Unpaid invoices: correctly left with no payment | 100.0% [85.1-100.0] |
| Clean invoices with no finding (G4 ≥ 98%) | n/a |

## Detection per error type

A finding raised on an invoice that carries a *different* injected error or soft pattern is listed separately from a false alarm on a clean invoice. Example: a near-duplicate that bills more than the PO allows is labelled NEAR_DUPLICATE, and the matcher raises PO_MISMATCH on it.

| Code | Recall | False alarms on clean invoices | Raised on another error type |
|---|---|---|---|
| GSTIN_INVALID | n/a | 0 | 0 |
| TAX_SPLIT_WRONG | n/a | 0 | 0 |
| TAX_RATE_MISMATCH | n/a | 0 | 0 |
| TOTAL_MISMATCH | n/a | 0 | 0 |
| FIELD_MISSING | n/a | 0 | 0 |
| DUPLICATE | n/a | 0 | 0 |
| PO_MISMATCH | n/a | 0 | 0 |
| PRICE_ANOMALY | n/a | 0 | 0 |
| PLACE_OF_SUPPLY_SUSPECT | 100.0% [94.9-100.0] | 0 | 0 |
| DATE_SUSPECT | 100.0% [94.9-100.0] | 0 | 0 |
| PAYMENT_MISMATCH | n/a | 0 | 0 |
