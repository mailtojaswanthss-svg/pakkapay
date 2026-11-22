# Rules + matching results (test split, true fields)

Commit `6830c8e` · data `data/synthetic/full` · 95% Wilson intervals in brackets.
**Development numbers: the GST config has 2 unverified part(s), so these results are not for publication** (`invoiceguard doctor` lists them).

Exact rules, PO match, bank reconciliation and supplier history, run on the ground-truth fields of every invoice in arrival order. This measures the checks themselves, without OCR errors.

## Matching

| Measure | Result |
|---|---|
| Invoices scored | 1967 |
| Right PO found, top 1 (G4 ≥ 95%) | 99.9% [99.6-100.0] |
| Paid invoices: exactly the right bank payments | 99.3% [98.8-99.6] |
| Unpaid invoices: correctly left with no payment | 98.9% [97.0-99.6] |
| Clean invoices with no finding (G4 ≥ 98%) | 99.9% [99.6-100.0] |

## Detection per error type

A finding raised on an invoice that carries a *different* injected error or soft pattern is listed separately from a false alarm on a clean invoice. Example: a near-duplicate that bills more than the PO allows is labelled NEAR_DUPLICATE, and the matcher raises PO_MISMATCH on it.

| Code | Recall | False alarms on clean invoices | Raised on another error type |
|---|---|---|---|
| GSTIN_INVALID | 100.0% [89.3-100.0] | 0 | 0 |
| TAX_SPLIT_WRONG | 100.0% [86.2-100.0] | 0 | 0 |
| TAX_RATE_MISMATCH | 100.0% [85.1-100.0] | 0 | 0 |
| TOTAL_MISMATCH | 100.0% [88.6-100.0] | 0 | 0 |
| FIELD_MISSING | 100.0% [88.6-100.0] | 0 | 0 |
| DUPLICATE | 100.0% [84.5-100.0] | 0 | 7 |
| PO_MISMATCH | 100.0% [85.1-100.0] | 0 | 14 |
| PRICE_ANOMALY | 96.0% [80.5-99.3] | 0 | 16 |
| PLACE_OF_SUPPLY_SUSPECT | n/a | 0 | 0 |
| DATE_SUSPECT | n/a | 1 | 0 |
| PAYMENT_MISMATCH | 100.0% [83.9-100.0] | 1 | 0 |
