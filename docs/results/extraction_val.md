# Extraction results (val split)

Commit `d4d3606-dirty` · data `data\synthetic\full` · 95% Wilson intervals in brackets.
Development numbers on the validation split; test-split numbers are reported once per milestone.

## By engine, file type and layout

| Engine | Files | Layouts | Invoices | Header fields | Line-item cells | All correct | p50 s | p95 s |
|---|---|---|---|---|---|---|---|---|
| paddle | image-clean | seen layout | 163 | 99.6% [99.2-99.8] | 48.6% [46.3-51.0] | 20.9% [15.3-27.7] | 0.40 | 0.47 |
| paddle | image-heavy | seen layout | 79 | 41.7% [38.7-44.7] | 0.1% [0.0-0.6] | 0.0% [0.0-4.6] | 0.19 | 0.25 |
| paddle | image-mild | seen layout | 155 | 95.4% [94.4-96.2] | 29.9% [27.8-32.1] | 0.0% [0.0-2.4] | 0.33 | 0.40 |
| pdf_text | pdf | seen layout | 391 | 100.0% [99.9-100.0] | 100.0% [99.9-100.0] | 100.0% [99.0-100.0] | 0.02 | 0.03 |
| tesseract | image-clean | seen layout | 163 | 88.2% [86.8-89.5] | 81.8% [80.0-83.6] | 41.1% [33.8-48.8] | 0.32 | 0.36 |
| tesseract | image-heavy | seen layout | 79 | 15.7% [13.6-18.0] | 0.0% [0.0-0.4] | 0.0% [0.0-4.6] | 0.24 | 0.40 |
| tesseract | image-mild | seen layout | 155 | 70.5% [68.4-72.4] | 40.6% [38.3-42.9] | 1.3% [0.4-4.6] | 0.29 | 0.35 |

## Per header field

| Field | paddle | pdf_text | tesseract |
|---|---|---|---|
| supplier_name | 88.9% [85.4-91.6] | 100.0% [99.0-100.0] | 51.1% [46.2-56.0] |
| supplier_gstin | 89.4% [86.0-92.1] | 100.0% [99.0-100.0] | 61.7% [56.8-66.4] |
| buyer_gstin | 81.4% [77.2-84.9] | 100.0% [99.0-100.0] | 60.7% [55.8-65.4] |
| invoice_number | 83.1% [79.1-86.5] | 100.0% [99.0-100.0] | 56.4% [51.5-61.2] |
| invoice_date | 83.9% [79.9-87.2] | 100.0% [99.0-100.0] | 71.8% [67.2-76.0] |
| place_of_supply | 88.9% [85.4-91.6] | 100.0% [99.0-100.0] | 63.7% [58.9-68.3] |
| po_number | 83.1% [79.1-86.5] | 100.0% [99.0-100.0] | 56.9% [52.0-61.7] |
| subtotal | 78.6% [74.3-82.3] | 100.0% [99.0-100.0] | 54.2% [49.2-59.0] |
| cgst | 99.7% [98.6-100.0] | 100.0% [99.0-100.0] | 99.5% [98.2-99.9] |
| sgst | 99.7% [98.6-100.0] | 100.0% [99.0-100.0] | 99.5% [98.2-99.9] |
| igst | 81.4% [77.2-84.9] | 100.0% [99.0-100.0] | 73.8% [69.3-77.9] |
| round_off | 83.9% [79.9-87.2] | 100.0% [99.0-100.0] | 60.2% [55.3-64.9] |
| total | 81.4% [77.2-84.9] | 100.0% [99.0-100.0] | 59.4% [54.5-64.2] |
