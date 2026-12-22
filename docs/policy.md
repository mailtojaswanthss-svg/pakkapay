# The payout policy (v2, Phase 6)

> **Demo, not tax advice.** Synthetic data and public information only. This page explains how InvoiceGuard decides what to propose; it is not a statement of anyone's tax position. Check every citation against the official text before relying on it.

The policy turns a status (from the matcher, the rules, or a verified model proposal) into an **action and amounts**. It is code in `src/invoiceguard/policy/`. It runs after the verifier and before any person approves anything. It never pays: it proposes, and a person approves every payout (Phase 8).

## The action table (`policy/actions.py`)

Outstanding = invoice total − what was already paid against it.

| Status | Action | GST held | Released | Legal basis (short) | What the agent may not do |
|---|---|---|---|---|---|
| `MATCHED` | Release in full | 0 | outstanding | s.16(2)(aa) and (c): the invoice is in GSTR-2B and the supplier filed GSTR-3B by the run date | Release more than outstanding (B1) |
| `NOT_IN_2B` | Release, GST held | all the GST | outstanding − hold | s.16(2)(aa): not furnished by the supplier and communicated to the buyer | Hold any of the taxable value (B2) |
| `SUPPLIER_3B_NOT_FILED` | Release, GST held | all the GST | outstanding − hold | s.16(2)(c); r.37A: the supplier has not paid the tax via GSTR-3B | Hold any of the taxable value (B2) |
| `TAX_MISMATCH` | Release, GST held | the shortfall (invoice tax − 2B tax, worked out by code) | outstanding − hold | s.16(2)(aa): credit is limited to what 2B shows | Hold more than the shortfall, or than the GST (B2) |
| `DUPLICATE` | Block | 0 | 0 | Booked twice or already paid: nothing is owed | Move any money (B9) |
| `WRONG_GSTIN` | Escalate | 0 | 0 | Credit follows the supplier's GSTIN; a person checks | Decide it alone |
| `CREDIT_NOTE` | Escalate | 0 | 0 | A credit note changes what is owed; a person checks | Decide it alone |
| `UNRESOLVED` | Escalate | 0 | 0 | Neither the rules nor a verified proposal settled it | Guess |

A hold never exceeds what is still owed: if earlier payments already cover more than the taxable value, only the remainder is held (found while writing the B1 re-check; it can't happen in the synthetic data, where advances are at most 50% of the taxable value).

**Holding GST back is a commercial practice, not a right in GST law.** The law decides whether the *buyer* may claim input tax credit; it says nothing about withholding money from a supplier. A real deployment needs a clause in each vendor contract allowing the hold. Without one, this policy should escalate instead of holding.

## The hard bounds (`policy/bounds.py`)

| # | Bound | How it is enforced | Tested by |
|---|---|---|---|
| B1 | Never release more than outstanding | Built into `decide`; re-checked | Property test over random prior payouts; a broken decision is caught |
| B2 | A hold covers GST only; the taxable value always goes out | Built into `decide`; re-checked | Property test over random shortfalls; a broken decision is caught |
| B3 | At most ₹20 lakh released to one vendor per batch | `apply_bounds`: the rest escalates | Three invoices against a small cap; caught when broken |
| B4 | At most ₹1.5 crore released per batch | `apply_bounds`: the rest escalates | Four invoices against a small cap; caught when broken |
| B5 | A model's status below confidence 0.9 never releases | `apply_bounds`: escalates as `UNRESOLVED` | Just below the limit escalates; at the limit releases |
| B9 | BLOCK moves no money | Built into `decide`; re-checked | A leaky block is caught |
| B10 | A hold is reviewed by invoice date + 150 days; past that it escalates | `apply_bounds` sets `hold_review_by`; escalates once due | Clock-injected: the day before holds, the due day escalates |
| B11 | A release above ₹5 lakh needs two different people | The approval queue waits for a second person; the executor re-checks before paying | One person refused under any spelling; exactly at the limit one is enough; the executor refuses a payment that skipped it |

- **Two jobs, kept apart.** `apply_bounds` changes decisions so they respect the bounds (it only ever lowers a release). `violations` re-derives every bound from the invoices alone and lists what is broken. The policy runs `violations` on its own output, and the payout executor will run it again just before money moves (Phase 9), so one layer's bug can't pay out alone.
- **Caps fill in invoice-id order,** so the result doesn't depend on the order decisions arrive in. A capped invoice keeps its status (the finding stands); only its money waits for a person.
- **The caps are the Owner's to set** (`settings.yaml`, `policy:`). The defaults sit above the development batches' real totals (largest vendor ₹17.6 lakh, largest batch ₹1.29 crore of correct releases), so they never fire on correct work there. They are a ceiling against mistakes.
- **150 days, not 180:** s.16(2)'s second proviso gives 180 days from the invoice date to pay the supplier. Reviewing at 150 leaves 30 days to act.
- **B8** (only a person, through one route, approves) is enforced and tested in the approval queue (Phase 8, [approval.md](approval.md)). **B6** (kill switch) stops approvals, and the executor checks it again right before each payout. **B7** (one idempotency key, at most one payout) is enforced by the executor and the gateway (Phase 9, [payouts.md](payouts.md)). The executor also re-runs `violations` (B1–B4, B9, B10) right before each payout.

**Measured on batches 1–2** (`eval/report.md`): every arm that ran has **0 bound violations**. No bound escalated anything, and the rules-only results are unchanged (390 of 400 right, 35 to a person). The model arms are not run yet (only the 10 pilot replies are saved).

**Every arm gets the same bounds,** so the arms still compare fairly. That includes B5 for arms 2 and 3, which have no verifier: a low-confidence model status can't release money in any arm.

## Legal basis, and how each line was checked

| Provision | What it says, in short | Checked against | Status |
|---|---|---|---|
| CGST Act s.16(2)(c) | Credit only if the tax charged has actually been paid to the Government (subject to s.41) | CBIC's consolidated CGST Act, "as on 31.08.2021" ([PDF](https://cbic-gst.gov.in/pdf/CGST-Act-Updated-31082021.pdf)) | ✅ Official text, as amended to Aug 2021 |
| CGST Act s.16(2), second proviso | If the buyer doesn't pay the supplier the value plus tax within 180 days of the invoice date, the credit taken is added to its output tax, with interest. The third proviso allows re-claiming it on payment | Same PDF | ✅ Official text as of Aug 2021. Later amendments (the Finance Act 2022 reworded it) were **not** seen in an official copy |
| CGST Act s.16(2)(aa) | Credit only if the supplier furnished the invoice in its statement of outward supplies and it was communicated to the buyer under s.37 (in force from 1 Jan 2022) | Secondary sources only (publishers' commentary). Not in the Aug 2021 consolidation | ⚠️ **Unverified**: check the current CBIC text |
| CGST Rules r.37A | If the supplier hasn't furnished GSTR-3B for the period by 30 September after the end of the financial year, the buyer reverses the credit by 30 November; it may re-claim once the supplier files | Notification 26/2022-Central Tax, 26 Dec 2022, para 6 ([PDF](https://gstcouncil.gov.in/sites/default/files/2024-05/ct26-2022.pdf)) | ✅ Official notification text |
| CGST Rules r.37 | Reversal when the supplier isn't paid within 180 days; amended from 1 Oct 2022 to "pay or reverse", in proportion to the amount unpaid | Same notification, para 5 (the amendment only) | ✅ for the amendment; the full current rule was not read |

How this was checked (12 Dec 2026): CBIC's HTML law pages failed with a certificate error, so the two official PDFs were downloaded and their text extracted locally. Secondary sources were used only to find what to check. Open items are in [gst_verification_checklist.md](gst_verification_checklist.md), section L.

**A 2025 court ruling to watch:** a December 2025 KPMG note reports that a High Court read down s.16(2)(aa), requiring a hearing before credit is denied to a bona fide buyer for a supplier's default. This doesn't change what the policy proposes (it holds GST; it doesn't deny credit), but a real deployment should check the current position.

## Tests

`tests/test_bounds.py` (one "holds" and one "bites" test per bound, property tests that random batches of bounded decisions never break a bound and that bounds only ever lower a release) and `tests/test_policy.py` (the action table).
