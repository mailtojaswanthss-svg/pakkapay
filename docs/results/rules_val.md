# Rules-only results (val split)

Commit `c610781` · data `data\synthetic\full` · 95% Wilson intervals in brackets.
**Development numbers: the GST config has 2 unverified part(s), so these results are not for publication** (`invoiceguard doctor` lists them).

Week-3 rules only. Variants that need PO, bank or history data (week 4) are left out of recall: DATE_SUSPECT outside PO validity / after payment, and DUPLICATE with a new number. `true` = ground-truth fields; other columns = fields extracted by that engine from that engine's files.

## Precision on invoices that should raise nothing

| Engine | Invoices | Clean invoices with no finding (G4 ≥ 98%) | Soft-pattern invoices with no finding |
|---|---|---|---|
| true | 784 | 100.0% [99.4-100.0] | 100.0% [94.2-100.0] |
| pdf_text | 387 | 100.0% [98.8-100.0] | 100.0% [87.5-100.0] |
| paddle | 397 | 63.6% [58.2-68.7] | 62.9% [46.3-76.8] |
| tesseract | 397 | 28.8% [24.1-34.0] | 42.9% [28.0-59.1] |

## Recall and precision per error type (G4: recall ≥ 95% on true fields)

| Code | true recall | true precision | pdf_text recall | pdf_text precision | paddle recall | paddle precision | tesseract recall | tesseract precision |
|---|---|---|---|---|---|---|---|---|
| GSTIN_INVALID | 100.0% [67.6-100.0] | 100.0% [67.6-100.0] | 100.0% [43.9-100.0] | 100.0% [43.9-100.0] | 80.0% [37.6-96.4] | 23.5% [9.6-47.3] | 40.0% [11.8-76.9] | 6.9% [1.9-22.0] |
| TAX_SPLIT_WRONG | 100.0% [77.2-100.0] | 100.0% [77.2-100.0] | 100.0% [51.0-100.0] | 100.0% [51.0-100.0] | 100.0% [70.1-100.0] | 100.0% [70.1-100.0] | 55.6% [26.7-81.1] | 83.3% [43.6-97.0] |
| TAX_RATE_MISMATCH | 100.0% [77.2-100.0] | 100.0% [77.2-100.0] | 100.0% [67.6-100.0] | 100.0% [67.6-100.0] | 80.0% [37.6-96.4] | 33.3% [13.8-60.9] | 20.0% [3.6-62.4] | 16.7% [3.0-56.4] |
| TOTAL_MISMATCH | 100.0% [80.6-100.0] | 100.0% [80.6-100.0] | 100.0% [64.6-100.0] | 100.0% [64.6-100.0] | 88.9% [56.5-98.0] | 22.9% [12.1-39.0] | 88.9% [56.5-98.0] | 17.8% [9.3-31.3] |
| FIELD_MISSING | 100.0% [77.2-100.0] | 100.0% [77.2-100.0] | 100.0% [61.0-100.0] | 100.0% [61.0-100.0] | 100.0% [64.6-100.0] | 5.6% [2.7-11.1] | 100.0% [64.6-100.0] | 2.6% [1.3-5.4] |
| PLACE_OF_SUPPLY_SUSPECT | n/a | n/a | n/a | n/a | n/a | n/a | n/a | 0.0% [0.0-79.3] |
| DATE_SUSPECT | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| DUPLICATE | 100.0% [43.9-100.0] | 100.0% [43.9-100.0] | 100.0% [20.7-100.0] | 100.0% [20.7-100.0] | 50.0% [9.5-90.5] | 100.0% [20.7-100.0] | 50.0% [9.5-90.5] | 50.0% [9.5-90.5] |
