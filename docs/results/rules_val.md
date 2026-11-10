# Rules-only results (val split)

Commit `8e9cb8b-dirty` · data `data\synthetic\full` · 95% Wilson intervals in brackets.
**Development numbers: the GST config has 2 unverified part(s), so these results are not for publication** (`invoiceguard doctor` lists them).

Week-3 rules only. Variants that need PO, bank or history data (week 4) are left out of recall: DATE_SUSPECT outside PO validity / after payment, and DUPLICATE with a new number. `true` = ground-truth fields; other columns = fields extracted by that engine from that engine's files.

## Precision on invoices that should raise nothing

OCR output that isn't confident goes to human extraction first and isn't scored here (no LLM re-read in this run, so this is the most human work it could take).

| Engine | Invoices | Sent to a human first | ...of which carry an error | Checked automatically | Clean invoices with no finding (G4 ≥ 98%) | Soft-pattern invoices with no finding |
|---|---|---|---|---|---|---|
| true | 784 | 0.0% [0.0-0.5] | 0 | 784 | 100.0% [99.4-100.0] | 100.0% [94.2-100.0] |
| pdf_text | 387 | 0.0% [0.0-1.0] | 0 | 387 | 100.0% [98.8-100.0] | 100.0% [87.5-100.0] |
| paddle | 397 | 59.7% [54.8-64.4] | 24 | 160 | 97.7% [93.4-99.2] | 100.0% [77.2-100.0] |
| tesseract | 397 | 99.2% [97.8-99.7] | 34 | 3 | 100.0% [34.2-100.0] | n/a |

## Recall and precision per error type (G4: recall ≥ 95% on true fields)

| Code | true recall | true precision | pdf_text recall | pdf_text precision | paddle recall | paddle precision | tesseract recall | tesseract precision |
|---|---|---|---|---|---|---|---|---|
| GSTIN_INVALID | 100.0% [67.6-100.0] | 100.0% [67.6-100.0] | 100.0% [43.9-100.0] | 100.0% [43.9-100.0] | n/a | n/a | n/a | n/a |
| TAX_SPLIT_WRONG | 100.0% [77.2-100.0] | 100.0% [77.2-100.0] | 100.0% [51.0-100.0] | 100.0% [51.0-100.0] | 100.0% [34.2-100.0] | 100.0% [34.2-100.0] | n/a | n/a |
| TAX_RATE_MISMATCH | 100.0% [77.2-100.0] | 100.0% [77.2-100.0] | 100.0% [67.6-100.0] | 100.0% [67.6-100.0] | 100.0% [43.9-100.0] | 100.0% [43.9-100.0] | n/a | n/a |
| TOTAL_MISMATCH | 100.0% [80.6-100.0] | 100.0% [80.6-100.0] | 100.0% [64.6-100.0] | 100.0% [64.6-100.0] | 100.0% [51.0-100.0] | 57.1% [25.0-84.2] | n/a | n/a |
| FIELD_MISSING | 100.0% [77.2-100.0] | 100.0% [77.2-100.0] | 100.0% [61.0-100.0] | 100.0% [61.0-100.0] | n/a | n/a | n/a | n/a |
| PLACE_OF_SUPPLY_SUSPECT | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| DATE_SUSPECT | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| DUPLICATE | 100.0% [43.9-100.0] | 100.0% [43.9-100.0] | 100.0% [20.7-100.0] | 100.0% [20.7-100.0] | 100.0% [20.7-100.0] | 100.0% [20.7-100.0] | n/a | n/a |
