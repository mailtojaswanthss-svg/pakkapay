# Synthetic data

Everything here is generated from a seed by `src/invoiceguard/generator/`. No real company, customer or personal data is used. Every rendered invoice carries the footer *"Synthetic document generated for software testing. Not a real invoice."*

```bash
uv run invoiceguard generate --out data/synthetic/full          # ~3,000 invoices, about 2 min with rendering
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

## Known limitations (seed 42, 3,000 base invoices)

- Each hard error type has only about 30-50 examples, and the held-out set has 67 invoices. Per-type scores will have wide confidence intervals. Raise `n_invoices` or `error_rate` in `config/settings.yaml` if the eval needs more.
- The test split is about 31% of invoices, because test suppliers happened to get high volumes.
- PIN codes and street names are random; only state, GSTIN and tax logic are meant to be realistic.
- `config/hsn_rates.csv` and `config/state_codes.yaml` are **UNVERIFIED**. Synthetic data stays internally consistent either way, but verify both against CBIC before any real-invoice or published results.
