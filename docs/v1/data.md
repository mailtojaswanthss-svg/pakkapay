# Synthetic data

Everything here is generated from a seed by `src/invoiceguard/generator/`. No real company, customer or personal data is used. Every rendered invoice carries the footer *"Synthetic document generated for software testing. Not a real invoice."*

```bash
uv run invoiceguard generate --out data/synthetic/full          # ~6,200 invoices, about 3.5 min with rendering (306 MB)
uv run invoiceguard generate --out data/synthetic/sample --n-invoices 40
uv run invoiceguard load-db --data data/synthetic/full          # into SQLite
```

The same seed always gives byte-identical data (tested). Only `data/synthetic/sample/` is committed; regenerate the full set locally.

## Files

| File | Contents |
|---|---|
| `manifest.json` | Seed, settings used, counts per split, error type and file type |
| `suppliers.json` | 30 suppliers: name, GSTIN, state, items sold, usual prices, invoice numbering style, layout |
| `buyers.json` | One buyer company (one PAN) registered in Tamil Nadu (33) and Karnataka (29) |
| `layouts.json` | 20 procedural layouts; 4 marked `heldout` |
| `purchase_orders.json` | One PO per original invoice (taxable value, before GST) |
| `invoices.json` | **Ground truth**: exactly what is printed on each invoice |
| `bank_txns.csv` | Payments, with noise: 10-45 day delays, split payments, references without the invoice number, about 15% unpaid |
| `labels.json` | Per invoice: injected errors (code, hard/soft, variant), split, true PO id, true payment ids, layout, file, noise level |
| `files/` | Rendered invoices: about half text PDFs, half images at noise `clean` (PNG), `mild` or `heavy` (JPEG) |

## Injected errors

About 20% of invoices get one error, and some of those get two. **Hard** errors break a rule, so exact checks can catch them. **Soft** patterns pass every rule; only history and statistics can spot them (they're the ML's job).

| Code | Kind | Variants |
|---|---|---|
| `GSTIN_INVALID` | hard | wrong check character, wrong length, invalid state code |
| `TAX_SPLIT_WRONG` | hard | IGST on an intra-state sale, CGST+SGST on an inter-state sale |
| `TAX_RATE_MISMATCH` | hard | wrong slab for the date; **stale pre-22-Sep-2025 rate** still charged after the GST 2.0 change |
| `TOTAL_MISMATCH` | hard | line amount ≠ qty × rate, wrong grand total |
| `FIELD_MISSING` | hard | HSN/SAC, buyer GSTIN or place of supply missing |
| `DUPLICATE` | hard | same number resent; same items with a new number |
| `PO_MISMATCH` | hard | quantity or price differs from the PO; PO number that doesn't exist |
| `PRICE_ANOMALY` | hard | unit price 2.5-4× the supplier's usual (PO raised at that price too) |
| `PLACE_OF_SUPPLY_SUSPECT` | hard, **held out** | place of supply isn't the buyer's state (taxes follow it, so only the place is wrong) |
| `DATE_SUSPECT` | hard, **held out** | future date, outside PO validity, dated after its payment |
| `PAYMENT_MISMATCH` | hard | paid amount differs; payment reference names another invoice |
| `SPLIT_INVOICE` | soft | one order billed as two invoices, each under the ₹2,00,000 approval limit |
| `NEAR_DUPLICATE` | soft | copy with a new number and one quantity or price slightly changed |
| `QTY_UNUSUAL` | soft | quantity 5-10× usual (PO matches) |
| `ROUND_TOTAL` | soft | grand total is a suspiciously round figure |
| `PRICE_CREEP` | soft | a supplier's price for one item rises about 2.5% a month; labelled once ≥10% |
| `NEW_SUPPLIER_LARGE` | soft | a supplier that started late bills a very large first invoice |

## Splits (fixed at generation)

- `heldout_type`: every invoice with `DATE_SUSPECT` or `PLACE_OF_SUPPLY_SUSPECT`. Training never sees these error types.
- `test`: invoices from 10 suppliers never used in training. The 4 held-out layouts are used only by test suppliers.
- `train` / `val`: the remaining suppliers, 80/20 by invoice.

## Current dataset (seed 42, 6,000 base invoices, generated 1 Nov 2026)

From `data/synthetic/full/manifest.json`:

| | Count |
|---|---|
| Invoices (after duplicates and splits are added) | 6,241 |
| With at least one injected error | 1,489 (23.9%) |
| Error labels: hard / soft | 883 / 697 |
| Splits: train / val / test / heldout_type | 3,347 / 784 / 1,967 / 143 |
| Text PDFs / images | 3,077 / 3,164 |
| Bank transactions | 5,868 |

Each hard error type has 71-99 examples. `as_of_date` in the manifest (the generator's `end_date`) is "today" for date rules: an invoice is "in the future" if dated after it, never compared with the real clock.

## Known limitations

- 71-99 examples per hard type still gives per-type recall about ±10 points (95% interval). Report intervals, not single numbers.
- `NEW_SUPPLIER_LARGE` has only 2 examples by design (one per late-starting supplier), so it can't be scored; treat it as a demo case. `PRICE_CREEP` (265) dominates the soft labels because every later invoice in a creeping series is labelled.
- The test split is about 32% of invoices, because test suppliers happened to get high volumes.
- **Heavy noise is hard on purpose.** In a first check, PP-OCR read only 6 lines of a heavy-noise invoice, while GLM-OCR read nearly all of it, with single-character slips (`0`↔`O`, `3`→`1` in an HSN). It stays human-readable, so it remains the stress level.
- **Generator fixes found by the rules engine (week 3, regenerated 1 Nov 2026):** soft near-duplicate copies could be dated after `as_of_date` (an unlabelled future-date error), and a combined `FIELD_MISSING` could delete the HSN of the very line whose rate was already wrong, making that error undetectable. Both are fixed; a round-trip test now checks that clean and soft-pattern invoices raise no rule findings.
- PIN codes and street names are random; only state, GSTIN and tax logic are meant to be realistic.
- `config/hsn_rates.csv` and `config/state_codes.yaml` are **UNVERIFIED**. Synthetic data stays internally consistent either way, but verify both against CBIC before any real-invoice or published results.
