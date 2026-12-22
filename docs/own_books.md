# Checking your own books

> Demo, not tax advice. **Not yet tried on a real downloaded GSTR-2B file.** GSTN publishes no open format, so the reader follows two public sources: the example in [Vayana's API documentation](https://docs.enriched-api.vayana.com/routes/basic/gstn/apis/returns/Gstr-Download-Lite-Api/gstr-2b/) and the open-source [India Compliance](https://github.com/resilient-tech/india-compliance) app. Anything it doesn't recognise stops it with a reason.

Two files go in: your purchase list, and the GSTR-2B you download from the GST portal as JSON. Everything stays on your computer. Plain rules decide; no AI model sees real records.

## Try it with the example

```bash
uv run invoiceguard check-books --name "Example Shop" --purchases examples/own_books/purchases.csv --gstr2b examples/own_books/gstr2b.json --on 25-05-2026
```

1. The first run stops and writes two small question files in `data/private/books/answers/`.
2. Fill in the last column of each, then run the same command again. For the example: any date up to 25-05-2026 (or `not filed`) for the suppliers, and `LH/117` for the credit note.
3. `uv run invoiceguard open-books` shows the result in the browser. It prints how to make your account.

With `not filed` for Far Mills and a date for the others, ₹1,67,160.00 waits for approval, ₹16,920.00 of GST is held, and one invoice is set aside.

## The purchase list

A CSV with one line per invoice: supplier GSTIN, supplier name, invoice no, invoice date (day first), taxable value, CGST, SGST, IGST, total. HSN, place of supply and cess are optional. Common other headings work too. `--paid` takes a second CSV of payments already made (GSTIN, invoice no, amount, paid on), so nothing is paid twice.

## What it asks, and why

| Question | Why it can't be read from the file |
|---|---|
| When did each supplier file GSTR-3B? | No source shows it in GSTR-2B. The date in the file is for GSTR-1. The credit also needs the tax to be paid |
| Which invoice does each credit note reduce? | The note carries its own number only |

A blank answer stops the check. It is never read as "filed" or "no credit note".

## What it leaves for you

Listed on the Overview page and in `left_out.csv`, with the reason, and never queued for payment: invoices with a credit note, amended by the supplier, under reverse charge, with cess, marked "credit not available", without a supplier GSTIN, or already checked in an earlier batch.

## What stops it

One bad line stops the whole file, and up to 15 are listed at once: a date that isn't day-first, a negative amount, a total that doesn't add up, a number Excel shortened to `1.23E+11`, one invoice split over two lines, or a GSTR-2B for another business or month.

## Limits

- **TDS is not worked out.** Take it off before you pay.
- **Nothing is paid.** `pay` and `follow-up` refuse real books: one would pretend to pay, the other would make up next month's GSTR-2B. So held GST can't be re-checked against a real later GSTR-2B yet.
- There is no separate supplier list to compare with. A valid GSTIN belonging to the wrong company looks like a new supplier.
- Amounts are paid as taxable value plus GST. A round-off of up to ₹1 is ignored and reported.
- Import bills and ISD entries in GSTR-2B are counted and reported, not checked.
- If a large GSTR-2B comes in parts, give every part (`--gstr2b` once each). A missing part can't be noticed.

Tests: `tests/test_books.py`. Batch 1, written out the way a business would have it and read back, gets the same decision on every invoice that is checked, except where a wrong GSTIN can't be recognised without a supplier list. Those are still never paid in full.
