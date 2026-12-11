# Rules-only results (heldout_type split)

Commit `c610781` · data `data\synthetic\full` · 95% Wilson intervals in brackets.
**Development numbers: the GST config has 2 unverified part(s), so these results are not for publication** (`invoiceguard doctor` lists them).

Week-3 rules only. Variants that need PO, bank or history data (week 4) are left out of recall: DATE_SUSPECT outside PO validity / after payment, and DUPLICATE with a new number. `true` = ground-truth fields; other columns = fields extracted by that engine from that engine's files.

## Precision on invoices that should raise nothing

| Engine | Invoices | Clean invoices with no finding (G4 ≥ 98%) | Soft-pattern invoices with no finding |
|---|---|---|---|
| true | 143 | n/a | n/a |
| pdf_text | 69 | n/a | n/a |

## Recall and precision per error type (G4: recall ≥ 95% on true fields)

| Code | true recall | true precision | pdf_text recall | pdf_text precision |
|---|---|---|---|---|
| GSTIN_INVALID | n/a | n/a | n/a | n/a |
| TAX_SPLIT_WRONG | n/a | n/a | n/a | n/a |
| TAX_RATE_MISMATCH | n/a | n/a | n/a | n/a |
| TOTAL_MISMATCH | n/a | n/a | n/a | n/a |
| FIELD_MISSING | n/a | n/a | n/a | n/a |
| PLACE_OF_SUPPLY_SUSPECT | 100.0% [94.9-100.0] | 100.0% [94.9-100.0] | 100.0% [90.1-100.0] | 100.0% [90.1-100.0] |
| DATE_SUSPECT | 100.0% [84.5-100.0] | 100.0% [84.5-100.0] | 100.0% [72.2-100.0] | 100.0% [72.2-100.0] |
| DUPLICATE | n/a | n/a | n/a | n/a |
