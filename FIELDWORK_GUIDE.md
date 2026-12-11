# InvoiceGuard: Field-work and CA Interview Guide

Goal: check that the rules are correct, learn which errors really happen, and find out what a reviewer actually needs, **before** building them into code.

> Facts in this guide are from memory and public sources as of November 2026. Treat each one as "confirm with the CA", not as settled.

---

## 1. Who to talk to (aim for 4-6 people, 30-45 min each)

| Person | Why | How to find them |
|---|---|---|
| **A practising CA** (must) | Rule correctness, edge cases, ITC risk | Teacher's contacts, relatives, SRM commerce/management faculty, ICAI branch events |
| **A CA article student** (easy to reach) | Does the actual invoice checking day to day; knows the tools | CA students at college or on LinkedIn |
| **An accountant at a small business or MSME** | Pays supplier invoices; the real "before payment" user | Family businesses, local shops, the college admin office |
| **An accounts payable clerk at a mid-size company** (nice to have) | PO and payment matching, approvals | LinkedIn, internship contacts |
| **A shop or business owner** (nice to have) | Cost of mistakes, what they'd trust | Family and friends network |

---

## 2. Before the meeting

- [ ] Learn the GST basics in PLAN_v1.md, Part A1. Don't spend their time explaining CGST vs IGST to you.
- [ ] Print **one page** with your rule table (PLAN_v1.md, Part E) and **2 synthetic sample invoices**: one clean, one with errors.
- [ ] Prepare a 30-second pitch: *"I'm building a student project that checks GST invoices before payment, flags errors, explains them with the GST rule, and always lets a human decide. It uses fake data only. I want to make sure my rules match how it really works."*
- [ ] Ask permission to take notes. Record audio only if they explicitly agree.
- [ ] Say clearly: **you don't want any client invoices or client data**, only their knowledge and descriptions.

---

## 3. Questions for the CA

Ask the ★ questions first; skip the rest if time runs out.

### A. Check my rules (show the rule table)

1. ★ "Here are my 11 checks. Is any of them wrong, or stricter or looser than real practice?"
2. ★ "Is my CGST/SGST vs IGST logic right? Supplier state = place of supply → CGST + SGST; otherwise IGST."
3. ★ "How should I decide place of supply for goods when the bill-to and ship-to addresses differ?"
4. "For services, what's the simplest correct rule for place of supply in B2B?"
5. ★ "Which fields are truly mandatory on a B2B tax invoice (Rule 46)? Which are often missing in practice?"
6. "Invoice number rules: max 16 characters, unique within a financial year. Should I check both?"
7. "What tolerance do you use for round-off and small differences? Is ₹1 reasonable?"
8. "How do I check the HSN digits requirement (4 vs 6 digits by turnover)? Is it worth checking?"

### B. Rates and dates

9. ★ "After Notification 9/2025-CT(Rate), I understand the main slabs are 5/18/40%, with 28% kept for some goods like tobacco and special rates for gold. Is that right? Can you confirm the rates for my 13 HSN/SAC codes (`config/hsn_rates.csv`), especially air conditioners (8415) and cement (2523), both of which I have as 28% → 18%?"
10. ★ "If an invoice is dated before a rate change, which rate applies: invoice date, supply date or payment date? Should my rate table store an 'effective from' date?"
11. "Is compensation cess still relevant for any common goods?"

### C. Edge cases (so the system knows what it doesn't handle)

12. ★ "Which of these do businesses actually hit often, and how does each change the checks?"
    - Reverse charge (RCM) invoices
    - Composition dealers (bill of supply, no GST)
    - SEZ supplies (IGST even within the same state)
    - Credit and debit notes
    - Advance payments
    - Exports and imports
13. "E-invoicing: what's the current turnover threshold, and should I just check that an IRN/QR is present when the supplier is above it?"
14. "Anything else that commonly makes an invoice 'technically valid but still a problem'?"

### D. What actually goes wrong (feeds the generator)

15. ★ "What are the **top 5 invoice mistakes** you see most? Roughly how often, out of 100 invoices?"
16. ★ "What mistakes cost the most money (lost ITC, notices, penalties)?"
17. "What fraud or abuse patterns have you seen? Fake GSTINs, split invoices, inflated prices, duplicate billing?"
18. "How often does the GSTIN on an invoice belong to a cancelled or non-filing supplier? How do you check that today?"

### E. Input tax credit (why businesses care)

19. ★ "What are the main reasons ITC gets denied or reversed? Is it mostly a missing GSTR-2B match?"
20. "The 180-day payment rule: is it something you check before payment?"
21. "Which blocked credits (Section 17(5)) come up most in practice?"

### F. Workflow and tools

22. ★ "Walk me through what happens from when a supplier invoice arrives until it's paid. Who checks what, and when?"
23. "What tools do you use (Tally, Zoho, ClearTax, Excel, the GSTN offline tool)? What do they miss?"
24. "How long does checking one invoice take? Where's the most time wasted?"

### G. Would they trust it?

25. ★ "If a tool flagged an invoice, what would you need to see to trust the flag?"
26. "Is citing the rule or section useful, or just noise?"
27. "Would you ever let software approve an invoice automatically? Under what conditions?"
28. "What would make you ignore this tool completely?"

### H. Asks before you leave

29. ★ "Could you spend 30-60 minutes later reviewing my rate table and rule list?"
30. "Could I show you a demo in a few weeks and get your feedback on 20 explanations?" (This helps the explanation check, weakness 6.)
31. "Can I thank you by name in the README, or would you prefer to stay anonymous?"

---

## 4. Questions for accountants, AP clerks and owners (shorter list)

1. Walk me through paying a supplier invoice, step by step.
2. What do you check before you pay? What do you skip when busy?
3. What mistakes have you caught, or missed and regretted?
4. How do you match invoice to PO to payment today? What's annoying about it?
5. Have you ever paid an invoice twice or paid the wrong amount? How was it found?
6. What would a "this invoice needs attention" screen need to show you?
7. How much time would make a tool worth using?

---

## 5. Observation (if someone allows it)

Watch someone check 3-5 invoices (theirs, but **you don't take copies**). Note:
- the order they check things in
- what they look at first
- where they switch tools
- what they write down
- how long each invoice takes
- anything they do "from experience" that isn't a formal rule

These become your UI order and your soft-pattern ideas.

---

## 6. Ethics and privacy

- No client invoices, screenshots or documents leave their office. Notes only.
- Anonymise: write "CA 1, Chennai, 10 years" instead of names unless they agree to be named.
- Don't record without explicit permission.
- Don't present their opinions as official GST interpretation. The README says rules were "reviewed with practitioners", not "certified".
- Send a thank-you message after; share the finished project with them.

---

## 7. After each conversation (same day)

Fill this in while it's fresh, in `docs/fieldwork/notes-<n>.md` (anonymised):

| Section | What to write |
|---|---|
| Person | Role, years of experience, city (no name unless agreed) |
| Rules confirmed | Rule codes they agreed with |
| Rules to change | What and why |
| New edge cases | And whether we handle them or list them as out of scope |
| Top real errors + frequency | Feeds generator error rates |
| Workflow insights | Feeds UI and agent design |
| Quotes (with permission) | For the README and LinkedIn post |

---

## 8. How the answers change the project

| Finding | Where it goes |
|---|---|
| Rule corrections | `rules/*.py`, golden test file, `config/` |
| Rates and date rules | `hsn_rates.csv` with `effective_from` / `effective_to` |
| Real error frequencies | Generator injection rates, so synthetic data mirrors reality |
| Fraud patterns | Soft patterns for the ML (PLAN_v1.md, Part F) |
| Edge cases not handled | README "Out of scope" with reasons |
| What reviewers need to see | Review screen layout and explanation format |
| Demo feedback on explanations | Human-checked explanation sample |
| Practitioner review | README: "Rules reviewed with N practitioners (date)" |

---

## 9. Timeline

| When | What |
|---|---|
| Before week 1 | GST basics; book the CA and 1-2 others |
| Week 1 | CA interview → update the rule table, error rates, rate table |
| Week 3 | CA reviews the finished rule table and golden tests (30-60 min) |
| Week 5-6 | Demo session: CA or accountant rates 20 explanations |
