# InvoiceGuard

Checks Indian GST invoices **before payment**: it reads the invoice, validates it with exact GST rules, matches it to the purchase order and the bank payment, scores risk, explains each finding with a citation, and leaves every decision to a human.

**Status:** research prototype, in progress (weeks 1-2 core done of 6). See [PLAN.md](PLAN.md) for the full plan and [RESEARCH.md](RESEARCH.md) for how it compares with existing tools.

> Not tax or legal advice. Not affiliated with any company or government body. All published data is synthetic.

## What works so far

- **GSTIN validation** (`rules/gstin.py`): structure, state code, PAN shape and the mod-36 check character, with a reason for each failure.
- **Append-only, hash-chained audit log** (`db/audit.py`): database triggers block edits, and the hash chain detects tampering that bypasses them.
- **Synthetic data generator** (`generator/`): suppliers, POs, invoices, bank payments, 17 labelled error types (hard and soft), 20 procedural layouts (4 held out), text PDFs and noisy scan-like images, and leak-free splits. See [docs/data.md](docs/data.md).
- **Extraction** (`extraction/`): pdfplumber, PaddleOCR and Tesseract engines, a field mapper, and OCR-only GSTIN repair. Validation results: [docs/results/extraction_val.md](docs/results/extraction_val.md) (text PDFs 100%; image line items still weak).
- **Date-aware GST rate table** (`config/hsn_rates.csv`) covering the 22 Sep 2025 rate change. Post-change rates for 9 goods codes verified; the rest is still **UNVERIFIED**.
- **Solid foundation:**
  - validated settings (typos and bad values fail at startup)
  - Alembic migrations
  - privacy and verified-config guards in code
  - an environment `doctor`
  - CI and pre-commit hooks
  - 126 fast + 2 slow tests

## Quick start

Full install notes, including PaddlePaddle GPU on Windows and Ollama models: [docs/setup.md](docs/setup.md).

```bash
uv sync                                                  # Python 3.12 environment (dev + ocr groups)
uv run invoiceguard doctor                               # is this machine ready?
uv run pytest                                            # tests
uv run invoiceguard generate --out data/synthetic/full   # build the dataset
uv run invoiceguard load-db --data data/synthetic/full   # migrate + load into SQLite
```

## Documents

- [PLAN.md](PLAN.md): plan, pipeline, evaluation design, build order, progress log
- [egm-review/](egm-review/consolidated_review_report.md): independent review of the plan (stages 5-9)
- [RESEARCH.md](RESEARCH.md): existing tools, benchmarks, what's different
- [FIELDWORK_GUIDE.md](FIELDWORK_GUIDE.md): questions for CAs and accountants
- [docs/data.md](docs/data.md) · [docs/setup.md](docs/setup.md) · [docs/Review by Ultra Code.docx](docs/Review%20by%20Ultra%20Code.docx)

## Privacy

Local mode is the default. `data/private/` (an optional sanity set of your own invoices) is gitignored, never sent to cloud services (enforced in code and tested), and reported only as aggregate numbers. See [PLAN.md](PLAN.md), Part F.
