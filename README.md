# InvoiceGuard

Checks Indian GST supplier invoices **before payment**. It reads the invoice (text PDF or scanned image), runs exact GST checks, matches the invoice to its purchase order, its bank payment and the supplier's history, scores the risk with reasons, tells an OCR misread apart from a real error, and leaves every decision to a person, with a tamper-evident audit log.

> **Synthetic data only.** Every invoice, supplier, purchase order and bank line in this repository, and every number below, comes from a synthetic dataset this project generates. No real company's documents were used or published. Part of the GST configuration (pre-September-2025 rates for nine goods codes, four service codes, the state-code list) is **not yet verified** against official sources, so the results are development numbers ([checklist](docs/gst_verification_checklist.md)). Not tax or legal advice. Not affiliated with any company or government body.

**Status:** research prototype. Weeks 1-4 of the [plan](PLAN_v1.md) are built, plus the misread-vs-real-error verdict, an upload API and a review screen. 222 fast tests and 2 slow OCR tests. An upgrade to a verified payables agent is planned in [PLAN.md](PLAN.md); nothing from it is built yet.

![Review screen: a duplicate invoice with its finding, risk reasons, decision and audit trail](docs/img/review_screen.png)

## The problem

Accounts-payable teams check supplier invoices by hand before paying: Is the GSTIN real? Is the tax split right for an inter-state supply? Is the rate right for the HSN code on that date? Do the numbers add up? Does it match the purchase order? Was it already paid? Mistakes cost money: tax credit that can't be claimed, overpayments and duplicate payments.

Many invoices arrive as scans, which adds a second problem. When a check fails on a scanned invoice, either the invoice is wrong or the OCR misread it. A useful tool has to say which one, and it must never quietly "fix" a wrong invoice until it looks right. ([Limitations](#limitations) names the one place this tool can.)

## How it works

```mermaid
flowchart LR
    F[Invoice file] --> T{Text PDF?}
    T -- yes --> P[pdfplumber<br/>reads the text layer]
    T -- no --> O[PaddleOCR + field mapper<br/>+ GSTIN repair]
    O --> G{Every field<br/>confident?}
    G -- no --> H[A person reads it<br/>no checks run]
    P --> R[8 exact GST rules]
    G -- yes --> R
    R --> M[PO match · bank reconciliation<br/>· supplier history]
    M --> V[Verdict on OCR findings:<br/>blind LLM re-read,<br/>rules as referee]
    V --> K[Risk score: LightGBM<br/>+ calibration + top-3 SHAP reasons]
    K --> S[Review screen]
    H --> S
    S --> D[Person decides:<br/>approve · reject · needs fix]
    D --> A[(Hash-chained,<br/>append-only audit log)]
```

- **Exact where exact is possible.** GSTIN is a checksum, rates are a date-aware table lookup, totals are arithmetic. No model is involved in these checks.
- **Matching** finds the purchase order (exact number, else the best PO from the same supplier), reconciles bank payments (split payments, wrong references, wrong amounts; one payment is never used twice) and compares prices and quantities with the supplier's history.
- **Risk model** (LightGBM on 30 features, Platt-calibrated) ranks invoices, including *soft patterns* that pass every rule: split invoices, near-duplicates, unusual quantities, round totals, price creep. Its reasons are SHAP values, computed by LightGBM itself.
- **Verdict.** For a finding on a scanned invoice, a local LLM reads the fields behind that finding again *without being told what OCR read*. If both readings agree, it is a real error, unless the finding rests on line items, which are read only once. If the readings differ and the rule stops firing on the second reading, it is a misread. Anything else is "unsure". The verdict only labels a finding; it never removes one.
- **People decide.** The API has exactly one route that can approve an invoice, and approving an invoice with errors requires a written reason. Each review, and each decision, is stored in an audit log whose hash chain reveals any later edit.

## Results

Synthetic data, development numbers. The `test` split holds 10 suppliers and 4 layouts never used for training or tuning, and it was scored once, at the end of week 4. Each report records the commit it ran on. Brackets are 95% intervals: Wilson for proportions, bootstrap for PR-AUC.

**Reading the invoice** ([extraction_test.md](docs/results/extraction_test.md))

| Input | Header fields read correctly | Line-item cells |
|---|---|---|
| Text PDFs, pdfplumber (949) | 100.0% | 100.0% |
| Clean images, PaddleOCR, seen / unseen layouts | 97.0% / 99.7% | 99.9% / 99.9% |
| Mildly noisy images, PaddleOCR | 93.9% / 96.3% | 74.4% / 71.3% |
| Heavily noisy images, PaddleOCR | 22.8% / 60.3% | 0.0% / 6.4% |

**Checking it** ([rules_test.md](docs/results/rules_test.md), [matching_test.md](docs/results/matching_test.md))

| Measure (test split) | Result |
|---|---|
| Recall per hard error type, true fields | 100% for 8 of the 9 types in this split; PRICE_ANOMALY 96.0% [80.5-99.3] |
| Clean invoices that raise nothing, rules + matching | 99.9% [99.6-100.0] |
| Right purchase order found (top 1) | 99.9% [99.6-100.0] |
| Paid invoices matched to exactly the right bank payments | 99.3% [98.8-99.6] |
| Image invoices sent to a person because OCR wasn't confident | 64.6% [61.6-67.5] |
| Clean image invoices checked automatically that raise nothing | 99.3% [97.3-99.8] |

**Ranking risk** ([risk_test.md](docs/results/risk_test.md)): PR-AUC on unseen suppliers

| Errors | Rules | Rules + matching | + logistic regression | + LightGBM |
|---|---|---|---|---|
| All | 0.460 | 0.579 | 0.769 | **0.886** [0.866-0.904] |
| Soft patterns only | 0.213 | 0.288 | 0.539 | **0.748** [0.713-0.785] |

**Pre-registered hypotheses** ([PLAN_v1.md, Part G3](PLAN_v1.md))

| | Hypothesis | Result |
|---|---|---|
| H1 | Arithmetic rules flag ≥ 70% of image invoices where OCR changed a number | **Fail:** 27.2% [22.8-32.0]. Most misreads leave a field unreadable, so the sums can't be checked. The confidence gate catches those: 99.7% [98.4-100.0] are flagged or sent to a person (1 of 357 slipped through). |
| H2 | On soft patterns, LightGBM beats rules + matching (PR-AUC interval excludes 0) | **Pass:** +0.461 [+0.424 to +0.493] |
| H3 | Calibration error (ECE) ≤ 0.05 after calibration | **Fail:** 0.133. Calibrated on known suppliers, the scores under-state risk for new ones. The screen says so next to every score. |
| H4 | Explanations pass automatic number and citation checks | **Partly run:** explanations are fixed sentences that contain no numbers of their own (tested). Legal citations are left out until verified, so there was nothing to cite-check. |
| H5 | Only the human decision route can approve | **Pass:** a test calls every other route and finds nothing approved; one function sets "approved" and only that route calls it. |

Error types never seen in training (`heldout_type`, 143 invoices): every invoice raised a finding ([matching_heldout_type.md](docs/results/matching_heldout_type.md)). This comes from the rules, not from the model generalising.

**Telling misreads from real errors** ([verdict_val.md](docs/results/verdict_val.md), validation split): 201 findings on 165 scanned invoices. **No real error was called a misread** (0 of 31 [0.0-11.0]) and no OCR misread was blamed on the supplier (0 of 170 [0.0-2.2]). It labelled 62.9% of misreads and 61.3% of real errors correctly; the other 37.3% stay *unsure* for a person to decide. Every finding is listed in [verdict_val_findings.csv](docs/results/verdict_val_findings.csv). One of the 165 second readings timed out and counts as unsure.

## Limitations

- **Synthetic data flatters every number.** One person wrote both the generator and the checks, and the soft patterns are simple. The test split shows the gap: PR-AUC is 0.996 on validation suppliers and 0.886 on new ones. Nothing has been tried on real invoices yet.
- **Scans are the weak spot.** Heavily noisy images are mostly unreadable, and about 65% of image invoices go to a person before any check runs. Tesseract is too weak to check anything automatically.
- **The risk score ranks better than it measures.** H3 failed. At the 0.5 threshold, the model flags only 27% of soft-pattern invoices from new suppliers. Treat the score as an ordering, not a probability.
- **The verdict re-reads header fields only.** Findings that rest on line items are never called "real", and two readers can make the same mistake. It was measured before the confidence gate, to have enough findings. After the gate, few findings on scans remain, so in practice it is a hint for the reviewer, not a filter.
- **GSTIN repair can hide a wrongly printed GSTIN.** On one validation scan, the repair "fixed" an invalid check character so the GSTIN passed its checksum. Repaired values always go to a person, and the screen shows the printed text next to the repaired value, but the repair itself can't tell a misread from a misprint.
- **GST configuration is partly unverified** (see the checklist). There are no legal citations yet, and the rules don't cover credit notes, reverse charge, exports or multi-page invoices ([non-goals](PLAN_v1.md)).
- **Demo-grade service.** One reviewer, localhost, no login, one upload at a time.

## Run it

Install notes, including PaddlePaddle GPU on Windows and the Ollama models: [docs/setup.md](docs/setup.md).

```bash
uv sync                          # Python 3.12; --no-group ocr skips the GPU OCR stack
uv run invoiceguard doctor       # checks GPU, OCR engines, Ollama models and config
uv run pytest -m "not slow"      # 219 tests; no GPU needed
```

**Demo** (walkthrough: [docs/demo.md](docs/demo.md)): start the API, then the review screen, and upload files from `data/synthetic/sample/files/`.

```bash
uv run fastapi dev                                 # API + docs at http://127.0.0.1:8000/docs
uv run streamlit run src/invoiceguard/ui.py        # review screen at http://localhost:8501
```

Text PDFs need nothing else. Images need the `ocr` group (PaddleOCR). The second reading needs [Ollama](https://ollama.com) with `qwen3.5:9b`. It only ever uses the local model, because an uploaded file could be a real invoice.

**Reproduce the numbers.** This generates about 6,200 invoices (around 300 MB). Use the `val` split; `test` is kept for milestones.

```bash
uv run invoiceguard generate --out data/synthetic/full
uv run invoiceguard eval-extraction --split val
uv run invoiceguard eval-rules --split val --engines true,pdf_text,paddle
uv run invoiceguard eval-matching --split val
uv run invoiceguard eval-risk --split val      # also saves the model to models/
uv run invoiceguard eval-verdict --split val
```

## Code map

| Path (`src/invoiceguard/`) | What it does |
|---|---|
| `generator/` | Synthetic suppliers, purchase orders, invoices and bank lines; 17 labelled error types; 20 layouts; leak-free splits |
| `extraction/` | pdfplumber, PaddleOCR and Tesseract; field mapper; GSTIN repair; blind re-read; human-extraction gate |
| `rules/` | The 8 exact GST checks |
| `matching/` | Purchase-order match, bank reconciliation, supplier history |
| `risk/` | Features, LightGBM, calibration, SHAP reasons |
| `verdict.py`, `explain.py` | Misread or real error; plain-language explanations |
| `review.py`, `store.py`, `api.py` | One upload end to end, storage, FastAPI routes |
| `ui.py` | Streamlit review screen |
| `db/` | SQLAlchemy models, Alembic migrations, hash-chained audit log |
| `evaluation/` | Every number in [docs/results/](docs/results/) |

## Documents

- [PLAN.md](PLAN.md): upgrade plan (verified payables agent), not built yet
- [PLAN_v1.md](PLAN_v1.md): version 1 plan, evaluation protocol, build order and progress log
- [docs/writeup.md](docs/writeup.md): short project write-up · [docs/demo.md](docs/demo.md): demo script · [docs/api.md](docs/api.md): API routes
- [RESEARCH.md](RESEARCH.md): existing tools and benchmarks
- [FIELDWORK_GUIDE.md](FIELDWORK_GUIDE.md): questions for chartered accountants
- [docs/data.md](docs/data.md) · [docs/setup.md](docs/setup.md) · [docs/gst_verification_checklist.md](docs/gst_verification_checklist.md)

## Privacy

Local mode is the default. `data/private/` (an optional sanity set of your own invoices) is git-ignored, refused by every cloud provider in code (tested), and reported only as aggregates. Uploads to the API are never sent to a cloud model.

## Licence

[MIT](LICENSE). The code is free to reuse. The synthetic data it generates describes no real company, and nothing here is tax or legal advice.
