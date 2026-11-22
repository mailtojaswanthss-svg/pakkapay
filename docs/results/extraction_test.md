# Extraction results (test split)

Commit `5a855cc` · data `data/synthetic/full` · 95% Wilson intervals in brackets.
Development numbers on the validation split; test-split numbers are reported once per milestone.
**Development numbers: the GST config has 2 unverified part(s), so these results are not for publication** (`invoiceguard doctor` lists them).

Line items are aligned to the true rows before scoring (G4), so a missed row costs only that row. Row recall = true rows found; row precision = found rows that are real.

## By engine, file type and layout

| Engine | Files | Layouts | Invoices | Header fields | Line-item cells | Row recall | Row precision | All correct | p50 s | p95 s |
|---|---|---|---|---|---|---|---|---|---|---|
| paddle | image-clean | seen layout | 259 | 97.0% [96.4-97.5] | 99.9% [99.7-100.0] | 100.0% [99.1-100.0] | 100.0% [99.1-100.0] | 68.7% [62.8-74.1] | 0.61 | 0.72 |
| paddle | image-clean | unseen layout | 139 | 99.7% [99.3-99.8] | 99.9% [99.5-100.0] | 100.0% [98.5-100.0] | 100.0% [98.5-100.0] | 94.2% [89.1-97.1] | 0.59 | 0.83 |
| paddle | image-heavy | seen layout | 132 | 22.8% [20.9-24.8] | 0.0% [0.0-0.3] | 0.0% [0.0-1.8] | n/a | 0.0% [0.0-2.8] | 0.20 | 0.26 |
| paddle | image-heavy | unseen layout | 72 | 60.3% [57.1-63.3] | 6.4% [4.9-8.4] | 34.1% [26.6-42.5] | 91.8% [80.8-96.8] | 0.0% [0.0-5.1] | 0.35 | 0.53 |
| paddle | image-mild | seen layout | 247 | 93.9% [93.0-94.6] | 74.4% [72.6-76.1] | 98.8% [97.2-99.5] | 96.1% [93.8-97.5] | 8.5% [5.6-12.6] | 0.48 | 0.62 |
| paddle | image-mild | unseen layout | 169 | 96.3% [95.4-97.0] | 71.3% [69.2-73.4] | 98.0% [95.7-99.1] | 97.7% [95.2-98.9] | 10.7% [6.8-16.2] | 0.48 | 0.66 |
| pdf_text | pdf | seen layout | 614 | 100.0% [100.0-100.0] | 100.0% [99.9-100.0] | 100.0% [99.6-100.0] | 100.0% [99.6-100.0] | 100.0% [99.4-100.0] | 0.03 | 0.06 |
| pdf_text | pdf | unseen layout | 335 | 100.0% [99.9-100.0] | 100.0% [99.9-100.0] | 100.0% [99.4-100.0] | 100.0% [99.4-100.0] | 100.0% [98.9-100.0] | 0.03 | 0.05 |
| tesseract | image-clean | seen layout | 259 | 62.0% [60.4-63.6] | 69.9% [68.2-71.7] | 88.2% [84.8-90.9] | 100.0% [99.0-100.0] | 6.2% [3.8-9.8] | 0.36 | 0.45 |
| tesseract | image-clean | unseen layout | 139 | 89.6% [88.1-90.9] | 98.6% [97.9-99.1] | 100.0% [98.5-100.0] | 100.0% [98.5-100.0] | 71.9% [64.0-78.7] | 0.37 | 0.49 |
| tesseract | image-heavy | seen layout | 132 | 15.6% [13.9-17.4] | 0.0% [0.0-0.3] | 0.0% [0.0-1.8] | n/a | 0.0% [0.0-2.8] | 0.36 | 0.54 |
| tesseract | image-heavy | unseen layout | 72 | 13.8% [11.7-16.1] | 0.0% [0.0-0.5] | 0.0% [0.0-2.8] | n/a | 0.0% [0.0-5.1] | 0.26 | 0.48 |
| tesseract | image-mild | seen layout | 247 | 51.8% [50.1-53.5] | 32.5% [30.7-34.3] | 68.0% [63.4-72.3] | 71.6% [67.0-75.8] | 0.0% [0.0-1.5] | 0.34 | 0.42 |
| tesseract | image-mild | unseen layout | 169 | 78.8% [77.0-80.4] | 53.9% [51.6-56.2] | 89.2% [85.2-92.3] | 85.5% [81.1-89.0] | 3.0% [1.3-6.7] | 0.33 | 0.41 |

## Per header field

| Field | paddle | pdf_text | tesseract |
|---|---|---|---|
| supplier_name | 86.3% [84.1-88.3] | 100.0% [99.6-100.0] | 37.7% [34.8-40.7] |
| supplier_gstin | 85.6% [83.3-87.6] | 100.0% [99.6-100.0] | 52.7% [49.6-55.7] |
| buyer_gstin | 75.2% [72.5-77.8] | 100.0% [99.6-100.0] | 53.3% [50.3-56.4] |
| invoice_number | 79.8% [77.2-82.1] | 100.0% [99.6-100.0] | 29.7% [26.9-32.5] |
| invoice_date | 82.7% [80.3-84.9] | 100.0% [99.6-100.0] | 62.9% [59.9-65.8] |
| place_of_supply | 84.4% [82.0-86.5] | 100.0% [99.6-100.0] | 39.9% [36.9-42.9] |
| po_number | 79.0% [76.4-81.4] | 100.0% [99.6-100.0] | 37.9% [35.0-40.9] |
| subtotal | 79.5% [76.9-81.8] | 100.0% [99.6-100.0] | 37.7% [34.8-40.7] |
| cgst | 98.9% [98.1-99.4] | 100.0% [99.6-100.0] | 97.2% [96.1-98.1] |
| sgst | 98.9% [98.1-99.4] | 100.0% [99.6-100.0] | 97.2% [95.9-98.0] |
| igst | 81.3% [78.8-83.6] | 100.0% [99.6-100.0] | 76.7% [74.0-79.2] |
| round_off | 81.9% [79.4-84.2] | 100.0% [99.6-100.0] | 57.4% [54.3-60.4] |
| total | 81.9% [79.4-84.2] | 100.0% [99.6-100.0] | 56.2% [53.1-59.2] |
