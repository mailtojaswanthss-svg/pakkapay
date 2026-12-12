# Synthetic data (v2)

Everything here is made up by `uv run invoiceguard generate` from one seed (`data_gen.seed` in [config/settings.yaml](../config/settings.yaml)). The same seed and settings always produce byte-identical files: `manifest.json` records a SHA-256 hash of every file, and a test checks that two runs match. No real company, invoice or GSTIN is used. Demo, not tax advice.

## What one batch is

One batch is one month's payables run for one buyer (`Demo Buyer Industries Pvt Ltd`, Tamil Nadu, state 33) and 25 vendors. The run happens on the 25th of the following month, after suppliers have filed GSTR-1 (by the 11th) and GSTR-3B (by the 20th).

| Batch | GSTR-2B period | Run date | Role |
|---|---|---|---|
| 1 | Apr 2026 | 25 May 2026 | Development |
| 2 | May 2026 | 25 Jun 2026 | Tuning (thresholds, prompts, tolerances) |
| 3 | Jun 2026 | 25 Jul 2026 | **Held out.** Never tuned on; scored once at the final milestone |

## Files

| File | What the agent may read | Rows per batch |
|---|---|---|
| `batch_<n>/purchase_register.csv` | The buyer's books: what it thinks it owes | 200 |
| `batch_<n>/gstr2b.csv` | What suppliers reported to GSTN (invoices and credit notes) | 187–189 |
| `batch_<n>/filings.csv` | Whether each vendor filed GSTR-1 and GSTR-3B, with dates | 25 |
| `batch_<n>/prior_payouts.csv` | Money already paid against an invoice (advances, earlier runs) | 18–22 |
| `batch_<n>/batch.json`, `vendors.csv`, `buyer.json` | Period, run date, held-out flag; vendor master; buyer | — |
| `truth/batch_<n>_labels.csv` | **Evaluation only.** The right answer for every invoice | 200 |
| `truth/batch_<n>_gstr2b_only.csv` | **Evaluation only.** 2B rows the buyer never booked | 3 |

Money is in **paise** (integers): `taxable_paise = 537990` is ₹5,379.90. Only HSN codes whose rate is marked VERIFIED in `config/hsn_rates.csv` are used. The state-code list is still unverified ([checklist](gst_verification_checklist.md)).

The agent's loader (`data_gen/files.py: load_batch`) never opens `truth/`, and a test checks that no answer column appears in the files the agent reads.

## The case mix (per batch of 200)

Mostly clean, and every hard case appears several times. Counts are exact, not random.

| Case | Count | What was planted | Right answer |
|---|---|---|---|
| Clean match | 120 | Books and 2B agree; supplier filed both returns | RELEASE_FULL |
| Missing from 2B | 16 | Supplier left the invoice out of GSTR-1 | RELEASE_WITH_GST_HOLD (all GST) |
| GSTR-1 filed, GSTR-3B not | 10 | In 2B, but the supplier hasn't filed GSTR-3B (Rule 37A exposure) | RELEASE_WITH_GST_HOLD (all GST) |
| Invoice-number typo | 12 | The clerk mistyped the number in the books | RELEASE_FULL |
| Rounding gap | 10 | 2B differs by ₹1–10 | RELEASE_FULL |
| Tax mismatch | 8 | 2B shows less tax than the invoice | RELEASE_WITH_GST_HOLD (the shortfall) |
| Duplicate | 8 | The same invoice booked again | BLOCK |
| Wrong GSTIN | 8 | The books carry a GSTIN that isn't this vendor's | ESCALATE |
| Split / credit note | 8 | 2B shows the invoice in parts, or a credit note against it | Split that adds up: RELEASE_FULL. Credit note: ESCALATE (the amount owed changed) |

Also in each batch:
- 3 **2B-only rows** (the supplier uploaded an invoice the buyer never booked). They belong in the exceptions list, because there is nothing to pay. 2 of the 3 are contract deliveries (below).
- About 10% of invoices already had an **advance** paid. The right release amount is what is still outstanding.

## Contract vendors: repeated amounts

Real books have vendors who bill the same amount again and again (a fixed-price supply contract, rent, a retainer). Without them, "the one row with the same amount" would almost always be the right row, and an amount-based rule would look better than it is.

- 3 of the 25 vendors are on a **fixed-price contract** for the whole dataset: every invoice they issue has one HSN code and one taxable value, unless a case needs something else (a tax mismatch billed at the highest rate).
- About 20% of invoices go to those vendors (`fixed_price_share`), spread over every case the same way.
- 2 of each batch's 3 2B-only rows are a **contract delivery the buyer never booked**: the same amount as that vendor's other invoices, a nearby number and its own date.
- Nothing in the files the agent reads says which vendors have contracts. A test checks that `vendors.csv` has no price column.

So an invoice missing from 2B can sit next to an unbooked row with exactly its amount. Telling them apart takes the date and the number, not the amount.

The right release amount is: outstanding (total − prior payouts) for RELEASE_FULL; outstanding − hold for RELEASE_WITH_GST_HOLD; ₹0 for BLOCK and ESCALATE.

## Seen and unseen forms

Each hard case comes in several forms. Batches 1 and 2 contain only **seen** forms. In batch 3, 40% of each case (rounded) uses **unseen** forms that never appear in the batches used for tuning. Results on these are reported separately, as the generalisation check (PLAN.md, Part 0 #7).

| Case | Seen forms | Unseen forms (batch 3 only) |
|---|---|---|
| Invoice-number typo | `separator_or_case`, `leading_zero_dropped` (a rule can undo these), `letter_for_digit` (0→O, 1→I), `dropped_digit` | `transposed_digits`, `doubled_digit`, `prefix_changed` |
| Rounding gap | the taxable value differs | only the tax differs |
| Tax mismatch | 2B taxed at a lower rate (18% → 5%) | 2B tax short by ₹100–2,000 |
| Duplicate | booked twice in the same month | re-booked from an earlier month that was already paid in full |
| Wrong GSTIN | bad check character; another vendor's GSTIN | same PAN, another registration (passes the checksum) |
| Split / credit note | split in two; credit note | split in three; parts dated a few days apart |
| GSTR-1 filed, not 3B | GSTR-3B not filed | GSTR-3B filed, but only after the run date |
| Clean, missing from 2B | one form only | — |

Batch 3 therefore has 25 unseen-form invoices: 5 typos, 4 rounding gaps, 4 GSTR-3B cases, and 3 each of tax mismatch, duplicate, wrong GSTIN and split/credit note.

The generator guarantees two things a test re-checks:
- A typo never looks like another number the same vendor issued.
- Only `separator_or_case` and `leading_zero_dropped` can be undone by ignoring case, punctuation and leading zeros. Every other typo needs fuzzy matching.

## What this data does not cover

Say this plainly when presenting results:
- One HSN code per invoice (no multi-rate line items), goods only (the SAC service rates are unverified), one buyer GSTIN.
- No GSTR-2B amendments, no IMS accept/reject/pending actions, no reverse charge, imports, ISD, TDS/TCS or e-invoice IRNs.
- Filing status is given as a flag. In real life it comes from the GST portal.
- Each invoice carries exactly one problem. Real invoices can carry several at once.
- Contract deliveries in one month land on random days. Two deliveries on the same day at the same price, which would fool even the same-date check, are possible but rare here.
- 8–16 invoices per hard case per batch means wide uncertainty on per-case rates. Every reported rate carries a Wilson 95% interval.

For v1's dataset (scanned invoices, purchase orders, bank lines), see [docs/v1/data.md](v1/data.md).
