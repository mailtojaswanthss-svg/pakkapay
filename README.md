# InvoiceGuard

Checks Indian GST invoices **before payment**: it reads the invoice, validates it with exact GST rules, matches it to the purchase order and the bank payment, scores risk, explains each finding with a citation, and leaves every decision to a human.

**Status:** rigorous student prototype, in progress (week 1 of 6). See [PLAN.md](PLAN.md) for the full plan and [RESEARCH.md](RESEARCH.md) for how it compares with existing tools.

> Not tax or legal advice. Not affiliated with any company or government body. All data is synthetic.

## What works so far

- **GSTIN validation** (`rules/gstin.py`): structure, state code, PAN shape and the mod-36 check character, with a reason for each failure.
- **Append-only, hash-chained audit log** (`db/audit.py`): database triggers block edits, and the hash chain detects tampering that bypasses them.
- **Synthetic data generator** (`generator/`): suppliers, POs, invoices, bank payments, 17 labelled error types (hard and soft), 20 procedural layouts (4 held out), text PDFs and noisy scan-like images, and leak-free splits. See [docs/data.md](docs/data.md).
- **Date-aware GST rate table** (`config/hsn_rates.csv`) covering the 22 Sep 2025 rate change. **UNVERIFIED**; check it against CBIC.

## Quick start

```bash
uv sync                                                  # Python 3.12 environment
uv run pytest                                            # tests
uv run invoiceguard generate --out data/synthetic/full   # build the dataset
uv run invoiceguard load-db --data data/synthetic/full   # load it into SQLite
```

## Privacy

Local mode is the default. `data/private/` (an optional sanity set of your own invoices) is gitignored, never sent to cloud services, and reported only as aggregate numbers. See [PLAN.md](PLAN.md), Part F.
