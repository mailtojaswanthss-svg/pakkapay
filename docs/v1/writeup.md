# InvoiceGuard: checking GST invoices before they are paid

*A solo research prototype. Every number below comes from synthetic invoices that the project generates; none comes from real company data.*

## The problem

Before a business in India pays a supplier, someone in accounts checks the invoice: is the GSTIN real, is the tax split right for an inter-state supply, is the rate right for that HSN code on that date, do the numbers add up, does it match the purchase order, has it already been paid? Mistakes cost money in tax credit that can't be claimed, overpayments and duplicate payments. Many invoices arrive as scans, which adds a harder question: when a check fails, is the invoice wrong, or did the OCR misread it?

## What I built

A pipeline that takes one invoice file and produces a review that a person decides on:

1. **Reading.** pdfplumber for text PDFs. PaddleOCR plus a rule-based field mapper for images, with a GSTIN repair that uses the checksum. A confidence gate sends unsure scans to a person instead of guessing.
2. **Exact checks.** Eight GST rules: GSTIN checksum, tax split, date-aware rate lookup, arithmetic, required fields, place of supply, dates and duplicates. They are code, not a model, because these questions have exact answers.
3. **Matching.** The purchase order, the bank payments (split payments and wrong references included, with no payment used twice) and the supplier's own price and quantity history.
4. **Risk.** A LightGBM model on 30 features, Platt-calibrated, with the top three SHAP reasons per invoice. It ranks "soft" patterns that no rule can catch, such as split invoices, near-duplicates and price creep.
5. **Misread or real error.** For findings on scans, a local LLM (Qwen via Ollama) reads the fields behind the finding again *blind*: it never sees what OCR read. Matching readings mean a real error. Different readings that make the rule stop firing mean a misread. Anything else is "unsure".
6. **People decide.** A FastAPI service with one approve route (approving an invoice with errors requires a reason), a Streamlit review screen, and an append-only, hash-chained audit log.

## How I measured it

Before seeing any results, I wrote down the evaluation rules and five hypotheses. Tuning happened only on the validation split. The test split holds 10 suppliers and 4 invoice layouts that training never saw, and a third split holds two error types that training never saw. The test split was scored once, at a milestone, and each report records its git commit. Every proportion has a Wilson 95% interval, and every PR-AUC a bootstrap interval.

## Results (test split, unseen suppliers)

| Measure | Result |
|---|---|
| Text-PDF fields read correctly | 100% |
| Clean scans, header fields (seen / unseen layouts) | 97.0% / 99.7% |
| Right purchase order found | 99.9% |
| Clean invoices with no false finding | 99.9% |
| Risk ranking, PR-AUC, all errors: rules + matching → + LightGBM | 0.579 → 0.886 |
| Risk ranking, PR-AUC, soft patterns only | 0.288 → 0.748 (H2 pass) |
| Misreads vs real errors (validation split) | 0 of 31 real errors called misreads; 63% of misreads and 61% of real errors labelled correctly, 37% left unsure |

## What didn't work, and what I learned

- **Two of my five hypotheses failed, and I kept them in the results.** Arithmetic checks caught only 27% of OCR number errors (target 70%), because most misreads leave a field unreadable rather than wrong. The confidence gate is what actually protects the pipeline: with it, 99.7% of those invoices are flagged or sent to a person. Calibration also failed on new suppliers (ECE 0.133, target 0.05). The score ranks well but under-states risk for suppliers it hasn't seen, and the screen says so.
- **Validation numbers can mislead.** On validation suppliers, logistic regression and LightGBM tied at a PR-AUC of 0.997 and 0.996. On unseen suppliers, LightGBM scored 0.886 against 0.769. Holding out whole suppliers was the most useful design decision in the project.
- **The tests found real bugs.** Two generator bugs surfaced through the rules engine. One test showed that an identical-file duplicate was triggering an LLM request it didn't need. Another showed that a newer FastAPI version hides an included router's routes from `app.routes`, which would have let an approval-path test pass while checking nothing.
- **Check the bad cases by hand.** The first verdict run reported one real error called a misread. Re-running that invoice showed my evaluation was wrong, not the verdict:
  - The finding was about the buyer's GSTIN, which OCR had misread. The injected error was in the supplier's GSTIN, and the evaluation had only compared error codes.
  - The same invoice showed that GSTIN repair can turn a misprinted GSTIN into a valid one.
  
  Both are fixed: the evaluation now compares the actual problem, and the screen shows the printed text next to the repaired value.

## Next steps

Calibrate on held-out suppliers rather than validation suppliers. Re-read line items in the verdict, not only header fields. Verify the remaining GST configuration against official notifications. Most important, test on real invoices with a chartered accountant, because synthetic data flatters every number above.

**Stack:** Python 3.12 · pdfplumber · PaddleOCR · Ollama (Qwen 3.5) · LightGBM · scikit-learn · FastAPI · Streamlit · SQLAlchemy + Alembic (SQLite) · pytest + Hypothesis · uv · ruff · mypy

## Resume bullets

Every number is measured on synthetic data and should be labelled that way wherever it is used.

- Built **InvoiceGuard**, a GST invoice checker in Python: PDF and OCR extraction (PaddleOCR), 8 exact GST rules, and purchase-order, bank and supplier-history matching. On a held-out synthetic test set of 1,967 invoices from unseen suppliers, it found the right purchase order for 99.9% of invoices and raised no false finding on 99.9% of clean ones.
- Trained a **calibrated LightGBM risk model with SHAP explanations** for fraud-like patterns that pass every rule. It raised PR-AUC on unseen suppliers from 0.29 (rules + matching) to 0.75 [0.71–0.79]. I reported the failed calibration target (ECE 0.133 against ≤ 0.05) rather than hiding it.
- Designed a **pre-registered evaluation** with held-out suppliers, layouts and error types, a budget of three looks at the test split, and Wilson and bootstrap intervals. It showed that arithmetic checks catch only 27% of OCR number errors, while a confidence gate plus arithmetic catches 99.7%.
- Made approval **human-only and tamper-evident**: a FastAPI service where a single route can approve (tested by calling every other route), a hash-chained append-only audit log, and a blind LLM re-read (local Qwen) that labels findings as OCR misreads or real errors (on 201 validation findings it never called a real error a misread, and left 37% for a person). The project has 221 automated tests and 84% coverage.
