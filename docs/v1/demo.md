# Demo script (about 3 minutes)

Everything here runs locally on synthetic invoices from `data/synthetic/sample/files/`. Steps 1–4 need only the base install. Step 5 also needs the `ocr` group (PaddleOCR) and Ollama with `qwen3.5:9b`.

## Setup (before recording)

```bash
uv sync
uv run fastapi dev                              # terminal 1: API on http://127.0.0.1:8000
uv run streamlit run src/invoiceguard/ui.py     # terminal 2: review screen on http://localhost:8501
```

To start from an empty queue, stop the API and delete `invoiceguard.db` and `data/uploads/` first.

## 1. The problem (20 s)

"Before an Indian business pays a supplier, someone checks the GST invoice by hand: GSTIN, tax split, rate, totals, purchase order, payment. InvoiceGuard does those checks, ranks the risk, and leaves every decision to a person. Everything you'll see is synthetic data."

## 2. A clean invoice (30 s)

Upload `INV000001.pdf`.

- **Every check passed:** rules, purchase order, bank payment and history.
- **Risk score 0.4%**, not flagged, with the three reasons that moved it.
- **Purchase order and payment:** `PO/25/00001` (exact match), and the payment matched by its bank reference.
- Open *What was read (pdf_text)*: every field came from the PDF's text layer, so no OCR was involved.

## 3. The same invoice again: a duplicate (40 s)

Upload `INV000001.pdf` a second time.

- **Error · DUPLICATE**: "Same file as invoice UP-…", with a plain-language explanation underneath.
- **Risk 100%**, flagged, and "number of rule errors" is the top reason.
- The payment now shows **unpaid**. The bank line was already matched to the first copy, and a payment is never used twice.

## 4. A person decides, and it's on the record (40 s)

- Choose **Approve**, type a name and leave the note empty. It is refused: *"Approving an invoice with 1 error finding(s) needs a note saying why."* No decision is preselected; the reviewer has to choose.
- Choose **Reject**, then **Record decision**. The screen shows *"Rejected by … Decisions are final."*
- Open **Audit trail**: the agent's review and the human's decision, each with its hash, and "Hash chain intact".
- Optional: open http://127.0.0.1:8000/docs. Only `POST /invoices/{id}/decision` can approve, and a test calls every other route to check that.

## 5. Scanned invoices (40 s)

This needs PaddleOCR and Ollama. The timings are from an RTX 4060 laptop GPU.

- **`INV000035.png`** (a clean scan) is checked automatically in about 7 s, because OCR was confident about every field.
  - **Error · TAX_RATE_MISMATCH:** "Line 3: 40% charged; HSN/SAC 998314 is 18% on 2025-12-23".
  - The verdict is **Unsure: check the paper**. A rate is a line-item cell, and the second reading only re-reads header fields, so it doesn't claim more than it checked.
- **`INV000041.png`** (a clean scan) gets **Check · DUPLICATE**: the same items, quantities, prices and total as an earlier invoice from this supplier, three days before, under a new invoice number.
  - The verdict is again **unsure**: the header fields read the same twice, but the match rests on line items that were read only once.
- **`INV000008.jpg`** (a heavily noisy scan) shows **Read it yourself**. Most fields couldn't be read, so no checks ran, and the screen lists what was missing. About two-thirds of test-split scans end up here: the system sends them to a person rather than guessing.
- Open *What was read*. Each value has a **printed** column next to it. If a GSTIN was repaired to pass its checksum, the reviewer still sees what the invoice actually says.

## Close (10 s)

"On a held-out test set of new suppliers, it finds the right purchase order 99.9% of the time, and the risk model lifts soft-pattern PR-AUC from 0.29 to 0.75. Two of my five pre-registered hypotheses failed, and the README says which and why."
