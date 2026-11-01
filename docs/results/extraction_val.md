# Extraction results (val split)

Commit `18c6329` · data `data\synthetic\full` · 95% Wilson intervals in brackets.
Development numbers on the validation split; test-split numbers are reported once per milestone.
**Development numbers: the GST config has 2 unverified part(s), so these results are not for publication** (`invoiceguard doctor` lists them).

Line items are aligned to the true rows before scoring (G4), so a missed row costs only that row. Row recall = true rows found; row precision = found rows that are real.

## By engine, file type and layout

| Engine | Files | Layouts | Invoices | Header fields | Line-item cells | Row recall | Row precision | All correct | p50 s | p95 s |
|---|---|---|---|---|---|---|---|---|---|---|
| paddle | image-clean | seen layout | 167 | 99.5% [99.2-99.7] | 99.2% [98.7-99.5] | 100.0% [98.7-100.0] | 100.0% [98.7-100.0] | 88.0% [82.2-92.1] | 1.50 | 1.74 |
| paddle | image-heavy | seen layout | 76 | 38.9% [35.9-41.9] | 2.4% [1.6-3.7] | 10.4% [6.4-16.5] | 39.5% [25.6-55.3] | 0.0% [0.0-4.8] | 0.70 | 0.94 |
| paddle | image-mild | seen layout | 154 | 94.4% [93.3-95.3] | 76.0% [73.8-78.0] | 99.6% [97.9-99.9] | 97.5% [94.8-98.8] | 8.4% [5.0-13.9] | 1.21 | 1.40 |
| pdf_text | pdf | seen layout | 387 | 100.0% [99.9-100.0] | 100.0% [99.9-100.0] | 100.0% [99.4-100.0] | 100.0% [99.4-100.0] | 100.0% [99.0-100.0] | 0.04 | 0.05 |
| tesseract | image-clean | seen layout | 167 | 85.2% [83.7-86.6] | 80.5% [78.6-82.3] | 98.0% [95.7-99.1] | 99.7% [98.1-99.9] | 34.7% [27.9-42.2] | 0.31 | 0.35 |
| tesseract | image-heavy | seen layout | 76 | 15.5% [13.4-17.9] | 0.0% [0.0-0.4] | 0.0% [0.0-2.6] | n/a | 0.0% [0.0-4.8] | 0.21 | 0.42 |
| tesseract | image-mild | seen layout | 154 | 69.5% [67.4-71.5] | 39.4% [37.0-41.8] | 77.0% [71.6-81.6] | 81.8% [76.6-86.1] | 0.0% [0.0-2.4] | 0.28 | 0.33 |

## Per header field

| Field | paddle | pdf_text | tesseract |
|---|---|---|---|
| supplier_name | 87.7% [84.1-90.5] | 100.0% [99.0-100.0] | 50.9% [46.0-55.8] |
| supplier_gstin | 89.7% [86.3-92.3] | 100.0% [99.0-100.0] | 61.2% [56.3-65.9] |
| buyer_gstin | 80.9% [76.7-84.4] | 100.0% [99.0-100.0] | 59.2% [54.3-63.9] |
| invoice_number | 81.9% [77.8-85.3] | 100.0% [99.0-100.0] | 53.1% [48.2-58.0] |
| invoice_date | 85.4% [81.6-88.5] | 100.0% [99.0-100.0] | 71.3% [66.6-75.5] |
| place_of_supply | 87.7% [84.1-90.5] | 100.0% [99.0-100.0] | 63.2% [58.4-67.8] |
| po_number | 81.6% [77.5-85.1] | 100.0% [99.0-100.0] | 55.4% [50.5-60.2] |
| subtotal | 77.8% [73.5-81.6] | 100.0% [99.0-100.0] | 51.1% [46.2-56.0] |
| cgst | 99.2% [97.8-99.7] | 100.0% [99.0-100.0] | 98.5% [96.7-99.3] |
| sgst | 99.5% [98.2-99.9] | 100.0% [99.0-100.0] | 98.7% [97.1-99.5] |
| igst | 81.6% [77.5-85.1] | 100.0% [99.0-100.0] | 75.3% [70.8-79.3] |
| round_off | 82.1% [78.0-85.6] | 100.0% [99.0-100.0] | 58.4% [53.5-63.2] |
| total | 81.9% [77.8-85.3] | 100.0% [99.0-100.0] | 58.4% [53.5-63.2] |
