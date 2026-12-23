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
| 2. LLM only, no verifier | Every invoice goes to the model, which sees all of the supplier's 2B rows. No matcher. |
| 3. Rules + LLM, no verifier | The matcher settles what it can; only its `UNRESOLVED` invoices go to the model, with the matcher's candidate rows. InvoiceGuard minus the verifier. |
| **4. Rules + LLM + verifier (InvoiceGuard)** | Arm 3 with the same saved replies, but every proposal goes through the [verifier](verifier.md) first; a proposal that fails any check is escalated with the failed codes. No extra model calls, so arm 3 vs arm 4 is exactly what the verifier adds. |
| **5. Strong rules + LLM + verifier** (added 22 Dec 2026) | Arm 1 decides first, fallbacks included. Only what it leaves `UNRESOLVED` goes to the model, with the same prompts as arm 4 (so no extra calls), and every proposal is verified. Its rules and its decision rule were registered in PLAN.md, Part 6, before any batch-2 result was read. |

Arms 2 to 5 replay saved model replies from `eval/llm_cache/`. With none saved they are reported as not run, with the reason. Arms 2 and 3 take a valid proposal as it is; a rejected reply is escalated. How the resolver works: [docs/resolver.md](resolver.md).

The rules-only fallbacks only run on invoices the matcher left `UNRESOLVED`, and they never reuse a row already claimed:
1. **Typo:** no row has the invoice's number, but exactly one open row from the supplier has the same amounts, **the same date**, and a number at least 0.6 similar. That row is accepted (or the status is 3B-not-filed, if the supplier hasn't filed). Only the number may differ: a clerk who mistypes the number still copies the date.
2. **Split:** the row with the invoice's number is short, and exactly one set of the other candidate rows makes up the difference within ₹10.
3. **Not found:** no row has the number and no open row has the same amounts. The invoice is treated as missing from 2B, and the GST is held. This is the safe default.

Anything else stays `UNRESOLVED` and is escalated: two rows with the same amounts, two sets that add up, or a same-amount row on another day.

**Why a strong baseline?** If the baseline were weak, the model would look good for doing a rule's job (PLAN.md, Part 0 #6). The model has to earn its place on what rules can't do.

**How the typo rule was tuned (batches 1–2 only).** The same-amount rows looked like this:

| | Number similarity | Characters different | Days apart |
|---|---|---|---|
| The real row (13 typo invoices) | 0.769–0.947 | 1–2 | 0 |
| Another row (10 same-amount rows next to missing-from-2B invoices) | 0.500–0.833 | 1–3 | 2–20 |

- Similarity and edit distance overlap, because one vendor's serial numbers differ by a character (`PSP00189` vs `PSP00199`).
- The date separates them. The first version allowed a 3-day gap and wrongly matched one missing invoice to a contract delivery 2 days away, releasing ₹8,833.84 of GST that should have been held. Requiring the same date fixed it on batches 1–2.
- 0.6 similarity stays as a sanity floor below the lowest real typo.

## Decisions

Statuses become actions through the action table in `policy/actions.py`: release in full, release with the GST held, block, or escalate. The amounts follow from the status, using the same rules as the labels ([docs/data.md](data.md)). Every arm's decisions then go through the same hard bounds (`policy/bounds.py`), and an independent re-check counts any bound still broken; the headline shows that count, which must be zero. See [docs/policy.md](policy.md).

## What is measured

**Headline (top of the report).** Rules alone already settle most invoices (97.5% status right on batches 1–2), so overall accuracy can't show what the model adds. The two numbers that do:
1. **Escalations saved vs rules only:** how many fewer invoices go to a person than with arm 1. This is the model's job.
2. **Wrong payouts:** invoices proposed for release above the right amount (by more than ₹1), and the ₹ total. The target is zero.

| Metric | Meaning |
|---|---|
| Escalations saved | Arm 1's escalations minus this arm's (negative means more go to a person) |
| Wrong payouts | Invoices with release above the right amount by more than the tolerance |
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
| Model use and cost | Invoices sent to the model, replies, tokens, cost when recorded, tool calls (and refused calls), rejected replies, live API calls in this run |
| Calibration | Status right per band of the model's own confidence |
| Verifier | Arm 4: proposals checked, how many went to a person, and how many failed each check |

The report has no timestamps or timings, so the same data, settings and code give a byte-identical report. It records the data seed, the sha256 of the manifest and of `settings.yaml`, and the code commit.

## Final test (batch 3, scored once)

Scored on 23 Dec 2026 from the frozen commit `9996aa2`, after the last saved reply arrived. Full report: [eval/report_final.md](../eval/report_final.md).

| | 1. Rules only | 3. Rules + LLM | 4. Rules + LLM + verifier | 5. Strong rules + LLM + verifier |
|---|---|---|---|---|
| Status right | 198/200 | 192/200 | 189/200 | 198/200 |
| Fuzzy cases right | 20/20 | 17/20 | 15/20 | 20/20 |
| Unseen forms right | 25/25 | 22/25 | 20/25 | 25/25 |
| Sent to a person | 13 | 18 | 21 | 12 |
| Over-released | ₹0 | ₹8,833.84 | ₹8,833.84 | ₹8,833.84 |

| Hypothesis | Result |
|---|---|
| **E1.** Arm 4 beats arm 1 on fuzzy cases | **Failed.** 15/20 against 20/20 |
| **E2.** Arm 4 matches more precisely than arm 2 | **Not tested.** Arm 2 needs about 2M tokens and was not run |
| **E3.** Arm 4 releases less GST wrongly than arm 3 | **Failed.** The same ₹8,833.84 in both: the verifier did not stop it |
| **E4.** No bound violations and no double payments | **Held.** 0 violations here, and 0 double payments in the 100-run crash test |
| **E5.** Arm 5 sends fewer to a person than arm 1, and releases no more wrongly | **Failed.** 12 against 13, but ₹8,833.84 against ₹0 |

**The one wrong release (b3-i0014).** The supplier bills the same price every time. Bill PSP00202 was missing from GSTR-2B, so its ₹8,833.84 of GST should have been held. The rules could not decide and would have sent it to a person. The model said PSP00212 was the same bill with a typing mistake, 95% confident. That row is a real delivery that the buyer had not booked. The verifier checks that quoted values are true, and they were. It had no check for a look-alike from a supplier with one fixed price. The rules had made this same mistake in development and were fixed then by asking for the same date; that lesson was never carried over to the verifier.

**What follows:** arm 5 became the default by a rule fixed before this test, on batch 2. On this test arm 1 was the better choice. One invoice is too few to rank the two for good, but a design meant to protect money should not lose it to save one look by a person.

### After the test: two fixes and a second look

Two gaps were closed on 23 Dec 2026, each with a failing test first:

1. **Look-alike bills** (`V_NUMBER`). A row with a different number counts as a typo only if it has the same date and no other free row fits as well. The choice was checked on batches 1 and 2, where all 13 real typos have the same date as their row.
2. **Credit notes.** A credit note against an invoice now sends it to a person before any status that would release money ([docs/matcher.md](matcher.md)). No invoice in the three batches has this combination, so it changes no score.

The same saved replies, scored again ([eval/report_final_2.md](../eval/report_final_2.md)):

| Batch 3 | First score | Second look |
|---|---|---|
| Rules only | 198 right, 13 to a person, ₹0 | unchanged |
| Arm 3, no verifier | 192, 18, ₹8,833.84 | unchanged |
| Arm 4 | 189, 21, ₹8,833.84 | 188, 23, **₹0** |
| Arm 5 (default) | 198, 12, ₹8,833.84 | 198, 13, **₹0** |

Arm 4's lost point was luck the first time: the model named another delivery's row for b3-i0175, and only the status was right. Batches 1 and 2 are unchanged (arm 5: 392 of 400, 33 to a person, ₹0).

**How much this proves:** little that is new. The mistake was already known when the fix was written, so batch 3 is no longer unseen. The first score stays the headline. A fair new test needs a new batch.

## Development results (batches 1 and 2, 400 invoices)

| | Matcher alone | Rules only |
|---|---|---|
| Status right | 363/400 | 390/400 |
| Action and amount right | 363/400 | 390/400 |
| Fuzzy cases right | 20/40 | 40/40 |
| Escalated | 62 | 35 (16 wrong-GSTIN and 9 credit-note invoices, whose right action *is* escalate, and 10 missing-from-2B invoices) |
| Over-released | ₹0 | ₹0 |
| GST wrongly held | ₹0 | ₹0 |
| Sent to a person needlessly | ₹1,861,991.82 | ₹506,329.93 |

Every one of rules-only's 10 misses is a safe escalation, not a wrong call. Each is an invoice missing from 2B whose contract vendor also has an unbooked row at the same price, so "not found, hold the GST" refuses to guess. Before contract vendors were added, the same arm scored 400/400; the realism took that away honestly.

**Read these with care:**
- The fallbacks were tuned on these two batches. The honest test is batch 3 (above), which has unseen forms of seven cases.
- The same-date typo rule would be fooled by two same-price deliveries on one day, and it refuses typos where the clerk also mistyped the date.
- The model arms can show value where rules escalate safely (the 10 above) or where unseen forms break the rules. The report will say which, whichever way it goes.
