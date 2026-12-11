# Rules-only results (test split)

Commit `1b67628` · data `data/synthetic/full` · 95% Wilson intervals in brackets.
**Development numbers: the GST config has 2 unverified part(s), so these results are not for publication** (`invoiceguard doctor` lists them).

Week-3 rules only. Variants that need PO, bank or history data (week 4) are left out of recall: DATE_SUSPECT outside PO validity / after payment, and DUPLICATE with a new number. `true` = ground-truth fields; other columns = fields extracted by that engine from that engine's files.

## Precision on invoices that should raise nothing

OCR output that isn't confident goes to human extraction first and isn't scored here (no LLM re-read in this run, so this is the most human work it could take).

| Engine | Invoices | Sent to a human first | ...of which carry an error | Checked automatically | Clean invoices with no finding (G4 ≥ 98%) | Soft-pattern invoices with no finding |
|---|---|---|---|---|---|---|
| true | 1967 | 0.0% [0.0-0.2] | 0 | 1967 | 100.0% [99.7-100.0] | 100.0% [99.0-100.0] |
| pdf_text | 949 | 0.0% [0.0-0.4] | 0 | 949 | 100.0% [99.4-100.0] | 100.0% [98.0-100.0] |
| paddle | 1018 | 64.6% [61.6-67.5] | 51 | 360 | 99.3% [97.3-99.8] | 100.0% [94.3-100.0] |

## Recall and precision per error type (G4: recall ≥ 95% on true fields)

| Code | true recall | true precision | pdf_text recall | pdf_text precision | paddle recall | paddle precision |
|---|---|---|---|---|---|---|
| GSTIN_INVALID | 100.0% [89.3-100.0] | 100.0% [89.3-100.0] | 100.0% [75.8-100.0] | 100.0% [75.8-100.0] | n/a | n/a |
| TAX_SPLIT_WRONG | 100.0% [86.2-100.0] | 100.0% [86.2-100.0] | 100.0% [78.5-100.0] | 100.0% [78.5-100.0] | 100.0% [51.0-100.0] | 100.0% [51.0-100.0] |
| TAX_RATE_MISMATCH | 100.0% [85.1-100.0] | 100.0% [85.1-100.0] | 100.0% [77.2-100.0] | 100.0% [77.2-100.0] | 100.0% [43.9-100.0] | 100.0% [43.9-100.0] |
| TOTAL_MISMATCH | 100.0% [88.6-100.0] | 100.0% [88.6-100.0] | 100.0% [80.6-100.0] | 100.0% [80.6-100.0] | 100.0% [56.6-100.0] | 71.4% [35.9-91.8] |
| FIELD_MISSING | 100.0% [88.6-100.0] | 100.0% [88.6-100.0] | 100.0% [83.2-100.0] | 100.0% [83.2-100.0] | n/a | n/a |
| PLACE_OF_SUPPLY_SUSPECT | n/a | n/a | n/a | n/a | n/a | n/a |
| DATE_SUSPECT | n/a | n/a | n/a | n/a | n/a | n/a |
| DUPLICATE | 100.0% [74.1-100.0] | 100.0% [74.1-100.0] | 100.0% [61.0-100.0] | 100.0% [61.0-100.0] | 100.0% [20.7-100.0] | 100.0% [20.7-100.0] |

## H1: do the arithmetic rules notice when OCR changes a number?

Image invoices with no injected TOTAL_MISMATCH, TAX_SPLIT_WRONG or TAX_RATE_MISMATCH, so a flag can only come from OCR. *Changed a number* = a header amount or line-item number read with the wrong value, or a line-item row lost or added (fields not read at all don't count). *Flagged* = TOTAL_MISMATCH or TAX_SPLIT_WRONG on the extracted fields, counted before the human-extraction gate.

| Engine | OCR changed a number | Flagged by arithmetic (H1 ≥ 70%) | Caught by the gate or arithmetic | OCR changed nothing | Flagged anyway |
|---|---|---|---|---|---|
| paddle | 357 | 27.2% [22.8-32.0] | 99.7% [98.4-100.0] | 629 | 0.2% [0.0-0.9] |

**H1 (paddle, the chosen engine):** 27.2% → **fail**
