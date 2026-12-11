# Misread or real error? (val split, paddle)

Commit `f938d43` · data `data/synthetic/full` · 95% Wilson intervals in brackets.
**Development numbers: the GST config has 2 unverified part(s), so these results are not for publication** (`invoiceguard doctor` lists them).

397 image invoices; 165 raised at least one finding on the extracted fields; 201 findings judged, with one blind re-read request per invoice to `qwen3.5:9b` (median 17.6 s per request, RTX 4060 Laptop GPU).

Truth: a finding is a real error if the same problem (same code; for GSTIN_INVALID the same party, for FIELD_MISSING a shared field) is raised on the invoice's true fields; otherwise extraction caused it, so it is a misread. Every judged finding is listed in `verdict_val_findings.csv`. Counted before the human-extraction gate: 12 of the 201 findings were on invoices that would have passed it.

## Confusion table (rows: truth, columns: verdict)

| Truth | n | misread | real_error | unsure |
|---|---|---|---|---|
| misread | 170 | 107 | 0 | 63 |
| real_error | 31 | 0 | 19 | 12 |

## What matters

| Measure | Result |
|---|---|
| Real errors called *misread* (the dangerous mistake; want 0) | 0.0% [0.0-11.0] |
| Misreads called *real error* (would blame the supplier for an OCR slip) | 0.0% [0.0-2.2] |
| Misreads correctly called misread | 62.9% [55.5-69.8] |
| Real errors correctly called real error | 61.3% [43.8-76.3] |
| Left *unsure* (a human decides) | 37.3% [30.9-44.2] |

### Only invoices that would have passed the gate

| Measure | Result |
|---|---|
| Real errors called *misread* (the dangerous mistake; want 0) | 0.0% [0.0-29.9] |
| Misreads called *real error* (would blame the supplier for an OCR slip) | 0.0% [0.0-56.1] |
| Misreads correctly called misread | 66.7% [20.8-93.9] |
| Real errors correctly called real error | 55.6% [26.7-81.1] |
| Left *unsure* (a human decides) | 41.7% [19.3-68.0] |

## By finding code (truth → verdict counts)

| Code | n | misread → misread | misread → real_error | misread → unsure | real → real_error | real → misread | real → unsure |
|---|---|---|---|---|---|---|---|
| FIELD_MISSING | 125 | 94 | 0 | 24 | 5 | 0 | 2 |
| GSTIN_INVALID | 17 | 6 | 0 | 8 | 3 | 0 | 0 |
| TAX_RATE_MISMATCH | 15 | 0 | 0 | 11 | 0 | 0 | 4 |
| TAX_SPLIT_WRONG | 9 | 0 | 0 | 0 | 6 | 0 | 3 |
| TOTAL_MISMATCH | 35 | 7 | 0 | 20 | 5 | 0 | 3 |
