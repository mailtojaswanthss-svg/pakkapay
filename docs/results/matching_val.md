# Rules + matching results (val split, true fields)

Commit `8e9cb8b-dirty` · data `data\synthetic\full` · 95% Wilson intervals in brackets.
**Development numbers: the GST config has 2 unverified part(s), so these results are not for publication** (`invoiceguard doctor` lists them).

Exact rules, PO match, bank reconciliation and supplier history, run on the ground-truth fields of every invoice in arrival order. This measures the checks themselves, without OCR errors.

## Matching

| Measure | Result |
|---|---|
| Invoices scored | 784 |
| Right PO found, top 1 (G4 ≥ 95%) | 99.9% [99.3-100.0] |
| Paid invoices: exactly the right bank payments | 99.6% [98.7-99.8] |
| Unpaid invoices: correctly left with no payment | 98.2% [93.8-99.5] |
| Clean invoices with no finding (G4 ≥ 98%) | 100.0% [99.4-100.0] |

## Detection per error type

A finding raised on an invoice that carries a *different* injected error or soft pattern is listed separately from a false alarm on a clean invoice. Example: a near-duplicate that bills more than the PO allows is labelled NEAR_DUPLICATE, and the matcher raises PO_MISMATCH on it.

| Code | Recall | False alarms on clean invoices | Raised on another error type |
|---|---|---|---|
| GSTIN_INVALID | 100.0% [67.6-100.0] | 0 | 0 |
| TAX_SPLIT_WRONG | 100.0% [77.2-100.0] | 0 | 0 |
| TAX_RATE_MISMATCH | 100.0% [77.2-100.0] | 0 | 0 |
| TOTAL_MISMATCH | 100.0% [80.6-100.0] | 0 | 0 |
| FIELD_MISSING | 100.0% [77.2-100.0] | 0 | 0 |
| DUPLICATE | 100.0% [67.6-100.0] | 0 | 5 |
| PO_MISMATCH | 100.0% [75.8-100.0] | 0 | 8 |
| PRICE_ANOMALY | 100.0% [74.1-100.0] | 0 | 8 |
| PLACE_OF_SUPPLY_SUSPECT | n/a | 0 | 0 |
| DATE_SUSPECT | n/a | 0 | 0 |
| PAYMENT_MISMATCH | 100.0% [81.6-100.0] | 0 | 0 |
