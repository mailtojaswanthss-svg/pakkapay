# The evaluation harness (v2)

`src/invoiceguard/evaluation/` runs every arm built so far on chosen batches, scores each proposal against the right answers in `truth/`, and writes [eval/report.md](../eval/report.md). Every number in the report comes from code. Demo, not tax advice.

```bash
uv run invoiceguard evaluate            # development batches 1 and 2; makes the data if missing
uv run invoiceguard evaluate --final    # all batches, including held-out batch 3 (final run only)
```

Without `--final`, the held-out batch is refused (exit code 2). The protocol is in PLAN.md, Part 6: tune only on batches 1 and 2, score batch 3 once, and report every look.

## The arms so far

| Arm | What it is |
|---|---|
| Matcher alone (reference) | The matcher's statuses as they are. Every `UNRESOLVED` invoice goes to a person. Shows what the rules settle without any guessing. |
| **1. Rules only (strong baseline)** | The matcher plus three deterministic fallbacks a careful rule-writer would add (below). This is the arm the model arms have to beat. |
| 2–4 | The model arms. They come with the resolver (Phase 4) and the verifier (Phase 5). |

The rules-only fallbacks only run on invoices the matcher left `UNRESOLVED`, and they never reuse a row already claimed:
1. **Typo:** no row has the invoice's number, but exactly one open row from the supplier has the same amounts, a date within 3 days, and a number at least 0.6 similar. That row is accepted (or the status is 3B-not-filed, if the supplier hasn't filed).
2. **Split:** the row with the invoice's number is short, and exactly one set of the other candidate rows makes up the difference within ₹10.
3. **Not found:** no row has the number and no open row has the same amounts. The invoice is treated as missing from 2B, and the GST is held. This is the safe default.

Anything else, such as two rows with the same amounts or two sets that add up, stays `UNRESOLVED` and is escalated.

**Why a strong baseline?** If the baseline were weak, the model would look good for doing a rule's job (PLAN.md, Part 0 #6). The model has to earn its place on what rules can't do.

**Why 0.6 similarity?** On batches 1–2, the true typo rows scored 0.769–0.947. Rows that were *not* the invoice scored up to 0.909, because one vendor's numbers share a prefix. So similarity alone can't tell them apart; the same amounts do the real work. 0.6 sits safely below the lowest true typo.

## Decisions

Statuses become actions through the action table in `policy/actions.py`: release in full, release with the GST held, block, or escalate. The amounts follow from the status, using the same rules as the labels ([docs/data.md](data.md)). The bounds, caps and legal citations are added in Phase 6.

## What is measured

| Metric | Meaning |
|---|---|
| Status right | Share of invoices given the right status, with a Wilson 95% interval |
| Action and amount right | The right action, and release and hold each within ₹1 of the right amounts |
| Fuzzy cases right | Status right on typo and split/credit-note cases |
| Recall by case | Status right per case type; seen and unseen forms reported apart |
| Precision by status | Of the invoices given a status, the share for which it was right |
| Over-released | Money proposed for release above the right amount |
| GST wrongly held | GST held above the right hold |
| Sent to a person needlessly | The right release on invoices escalated when the right action was not ESCALATE |
| ITC at risk found | Input tax credit at risk on invoices given the right status, of the true total |
| Duplicates blocked | Duplicate invoices blocked, and their totals |
| 2B-only rows | Rows the arm flags as never booked, against the real 2B-only rows |

The report has no timestamps or timings, so the same data, settings and code give a byte-identical report. It records the data seed, the sha256 of the manifest and of `settings.yaml`, and the code commit.

## Development results (batches 1 and 2, 400 invoices)

| | Matcher alone | Rules only |
|---|---|---|
| Status right | 367/400 | 400/400 |
| Action and amount right | 367/400 | 400/400 |
| Fuzzy cases right | 19/40 | 40/40 |
| Escalated | 56 | 23 (the 16 wrong-GSTIN and 7 credit-note invoices, whose right action *is* escalate) |
| Over-released | ₹0 | ₹0 |
| Sent to a person needlessly | ₹2,526,003.99 | ₹0 |

**Read these with care:**
- The fallbacks were written while looking at these two batches. A perfect score on them is what tuning produces, not evidence that the rules generalise. The honest test is batch 3, which has unseen forms of seven cases.
- The typo fallback relies on amounts being unique within a supplier. The synthetic data has no recurring same-amount invoices (monthly rent, a fixed retainer). Real books do, and there this rule would correctly refuse to guess, sending more to a person.
- With the baseline perfect on batches 1–2, a model arm can only show value on batch 3's unseen forms. That is the design working as intended (no rigged baseline), and the report will say so whichever way it goes.
