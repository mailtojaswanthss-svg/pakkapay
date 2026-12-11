# InvoiceGuard: research on what already exists

Researched 1 November 2026, before writing PLAN_v1.md. Most sources are vendor blogs, so feature claims are unverified marketing unless marked otherwise.

## 1. Commercial products

| Product / category | What it does | Overlap with InvoiceGuard |
|---|---|---|
| **GSTR-2B reconciliation tools** (ClearTax, GSTZen, GST Reconcile, Suvit, Vyapar TaxOne, ERPNext apps) | Match a purchase register against the government's GSTR-2B so input tax credit (ITC) is not lost. Output buckets: matched, amount mismatch, missing in 2B, missing in books | Medium: they check *after* booking, at return time. InvoiceGuard checks *before payment* |
| **GSTN Matching Offline Tool** (free, government) | Matches GSTR-2B against a purchase register in a fixed Excel/CSV template | Same as above, basic matching only |
| **AI Accountant** (India) | Invoice OCR, GSTIN validation, PO/GRN linking, syncs to Tally and Zoho Books | High: the closest Indian commercial match for extraction + three-way match |
| **Tally / Zoho Books** | Accounting software. Tally documents three-way matching as a process; neither markets native AI fraud detection | Low: they are where data ends up, not validators |
| **Global AP agents** (Stampli, Vic.ai, Ramp Agents for AP, AppZen, Basware) | Invoice coding, approval routing, anomaly/fraud detection | High on the agent and approval side, but not GST-aware |

Approval autonomy splits the global market:
- **Human-in-the-loop:** Stampli holds every AI-suggested entry for human review. Ramp's approval agent recommends and a person decides. Basware routes agent actions through "autonomy gates".
- **Autonomous:** Vic.ai markets "Autopilot" and fully autonomous approval flows.

InvoiceGuard's "never approves on its own" rule puts it in the first camp. That is a defensible design choice to explain in the README.

## 2. Open-source and student projects

| Project | What it has | What it lacks |
|---|---|---|
| [InvoxelAI](https://github.com/ayuxsh009/InvoxelAI) (FastAPI + Next.js + Postgres + PaddleOCR) | GST field extraction, GSTIN format check, arithmetic mismatch, duplicates, roles, audit log, dashboard | No PO/bank matching, no ML risk model, no RAG, no approval flow, no evaluation numbers. 0 stars |
| [gst-einvoice-mcp](https://pypi.org/project/gst-einvoice-mcp/) (PyPI, Tesseract) | Converts GST invoices to INV-01 e-invoice JSON. `validate_gstin` MCP tool (checksum, state code, PAN). Per-field provenance and OCR confidence | Not a validator or approval system. **Worth reading for your GSTIN checksum and MCP tool design** |
| [invoice-reader-openvino](https://huggingface.co/unnicr/invoice-reader-openvino) (Hugging Face) | PaddleOCR via OpenVINO, GSTIN repair using the mod-36 check character, JSON/CSV output | Extraction only |
| [Invosorter](https://dev.to/aneesh_hebbar_b79b2b92751/invosorter-27e) (Streamlit + Ollama/Gemma) | Local LLM extraction, validation, eval script. Its author found arithmetic checks catch OCR misreads | Single page only, no matching |
| [ICAI use case #250](https://ai.icai.org/usecases_details.php?id=250) (Excel VBA) | GSTR-2B reconciliation for CA firms, 4 colour-coded buckets, duplicate detection | Excel only, no extraction or ML |

## 3. Datasets and official APIs

- **SROIE, CORD:** standard document-understanding benchmarks, but they are *receipts*, not B2B invoices with line items. Fine for an OCR sanity check, not a substitute for your generator.
- **FATURA, MIDD:** invoice-oriented datasets mentioned as more relevant. Check their licences before use.
- **NIC e-invoice sandbox** (`einv-apisandbox.nic.in`): has a "Get GSTIN details" endpoint, but access needs registration and eligibility is restricted. Your plan already scopes real IRN/portal checks out, which fits.
- I found no free public GSTIN lookup API. Offline checksum validation is the realistic option, as planned.

## 4. Gaps InvoiceGuard fills

*Written as a plan on 1 Nov 2026. As built (22 Nov 2026):*
- *Explanations are fixed plain-language sentences; legal citations wait until they are verified, and there is no RAG.*
- *There is no agent loop: the pipeline is deterministic plus one blind LLM re-read.*
- *The audit log records every review and every decision.*

*See the [README](README.md) for what exists.*

Nothing found combines all of these:

1. **Pre-payment** checks. Existing GST tools reconcile at return time.
2. **Three-way match plus GST rules** in one pipeline. Indian tools do GST, global AP agents do matching.
3. **Calibrated ML risk scoring** layered on exact rules, with ablations.
4. **Explanations with citations** to public GST guidance (RAG). No project found does this.
5. **Agent restricted to read and propose**, with an append-only audit log.
6. **Published, re-runnable evaluation** with held-out error types. No open-source GST project found reports accuracy numbers.

Point 6 is the strongest differentiator for a portfolio project. Lead with it.

## 5. Suggested changes to the plan

- **Add "Related work"** to the README using sections 1 and 2, so reviewers see you know the field.
- **Learn from gst-einvoice-mcp** (GSTIN tool, per-field provenance) before writing `rules/gstin.py` and `agent/mcp_server.py`. Don't copy it; check the licence first.
- **Optional stretch, labelled "simulated":** a synthetic GSTR-2B file and a `NOT_IN_GSTR2B` finding. It is the most common real-world GST check and the one Indian users would expect.
- **Extraction baseline:** compare against an off-the-shelf OCR pipeline (PaddleOCR or Tesseract + pdfplumber) as the "existing tools" baseline in the extraction table.
- **Check rule dates:** vendor blogs mention 2026 GST portal validation changes. Verify anything you use against CBIC/GSTN directly. None of it changes the MVP.

## 6. What technology existing tools use

Commercial vendors almost never publish which model or OCR engine they use. Where a cell says "not disclosed", that is the finding.

| Tool | OCR / extraction | LLM / AI | GST-aware? | Published accuracy |
|---|---|---|---|---|
| Clear (ClearTax) | "Clear Capture" AI extraction | "Clear AI", described as proprietary ML models; no LLM confirmed | Yes: GSTIN validation, GSTR-1/2A/2B/IMS reconciliation | Not published |
| AI Accountant | "Invoice OCR" (engine not disclosed) | "AI-powered workflows", fuzzy duplicate detection; rule engine | Yes: GST validations, e-invoice IRN/QR checks | Not published |
| Stampli (Billy) | Pre-trained on large invoice volumes; model not disclosed | Suggests coding; human validates every suggestion | No | Claims "87% of finance work"; vendor figure |
| Vic.ai | Proprietary; not disclosed | Autonomous coding and approval ("Autopilot") | No | Not independently verified; a competitor calls its logic opaque |
| Ramp Agents for AP | Not disclosed | Agents recommend approvals, a person decides | No | "85% of fields correct first pass"; vendor figure |
| Nanonets / Docsumo / Rossum | Trained document-AI models | ML extraction plus workflow | Generic (no GST fields documented) | 95-99% claimed, usually header fields only, not line items |
| AWS Textract / Azure / Google Doc AI | Cloud invoice parsers | Pre-trained document models | No GST fields (no CGST/SGST/IGST, GSTIN, HSN) | One blog test: Textract 91%, Azure 86%, Google 68-84% |
| GPT-4o / Gemini (raw LLM) | OCR text or image in, JSON out | General LLM | Only if prompted | Same blog test: 86-91%; failures were dropped commas and misplaced decimals |
| InvoxelAI (open source) | PaddleOCR, EasyOCR fallback | Heuristics, no LLM | Yes: GSTIN format, GST arithmetic | None |
| Invosorter (open source) | Tesseract | Local Gemma via Ollama | Partly | Small eval script, no published table |
| gst-einvoice-mcp (open source) | Tesseract | Exposed as MCP tools | Yes: GSTIN checksum, INV-01 JSON | None |
| Research paper ([arXiv 2510.15727](https://arxiv.org/html/2510.15727v1)) | Docling (layout + OCR) vs LlamaExtract (LLM) | Schema-guided LLM | No | LLM 94% vs Docling 63% field accuracy; LLM 30 s/doc vs 10 s; Docling made 20 math errors, the LLM 0 |

**What this tells us:**
1. **LLMs beat plain OCR on accuracy, but are slower and cost money.** The paper's 94% vs 63% gap and 30 s vs 10 s per document is the trade-off our extraction ablation should measure on GST invoices.
2. **The typical failure is numbers.** LLMs drop commas and misplace decimals, and cloud parsers mislabel tax fields. Our arithmetic rules catch exactly this, so rules double as an extraction self-check. Invosorter's author saw the same thing.
3. **Cloud parsers don't know GST.** None document CGST/SGST/IGST, GSTIN or HSN fields. A GST-specific schema is needed.
4. **Vendor accuracy claims are header-field only and unverified.** Nobody publishes GST line-item accuracy. A re-runnable GST benchmark is a real gap.
5. **Low-confidence routing is often missing.** Textract returns confidences but has no built-in human-review routing. We route every low-confidence field to a human.

## 7. What the user gets: existing tools vs InvoiceGuard

| Output | GSTR-2B reco tools | AI Accountant / Clear | Global AP agents | Open-source GST projects | **InvoiceGuard** |
|---|---|---|---|---|---|
| When it runs | At return filing | Booking / filing | Before payment | On upload | **Before payment** |
| Extracted fields | – (needs your register) | Yes | Yes | Yes | Yes, **with a confidence per field** |
| Result format | Buckets: matched / mismatch / missing | Exception lists, audit trail | Coding + approval routing | JSON/CSV, flags | **Per-invoice findings: code, severity, evidence** |
| GST rules (GSTIN checksum, tax split, rate, totals) | Partial | Yes | No | Partial (format + arithmetic) | **Yes, 11 coded rules** |
| Match to PO | No | Yes | Yes | No | **Yes, with a match score** |
| Match to bank payment | No | Not clear | Partly | No | **Yes: by reference or amount, split payments, wrong reference or amount** |
| Duplicate detection | Input duplicates | Yes (fuzzy) | Yes | Exact only | **Exact + near-duplicate** |
| Price anomaly vs supplier history | No | No evidence | Some (AppZen) | No | **Yes: a rule (2× the supplier's median) plus model features** |
| Risk score | No | No evidence | Some, opaque | No | **Calibrated probability + top reasons** |
| Explanation why | Category name only | Reason codes | Little; Vic.ai criticised as opaque | No | **Plain-language text** (citations planned, not built) |
| Human decision | Implicit | Approver stamps | Varies (Vic.ai can auto-approve) | No | **Always human: approve / reject / needs-fix** |
| Audit log | No | Yes | Yes | InvoxelAI only | **Append-only and hash-chained: every review and decision** |
| Published accuracy | No | No | Vendor claims | No | **Yes, re-runnable from a seed** |
| Cost / openness | Paid or free tool | Paid SaaS | Paid SaaS ($$$) | Free, open | **Free, open, runs locally (Ollama)** |

**What one InvoiceGuard result looks like for the reviewer** (the 1 Nov plan; the [README](README.md) screenshot shows what was built, without the citation):
- **Status badge:** "Needs review: 2 errors, 1 warning, risk 0.81".
- **Extracted invoice:** each field with its confidence; low-confidence fields highlighted.
- **Findings list:** e.g. `TAX_SPLIT_WRONG` (error): "Supplier is in Tamil Nadu (33) and place of supply is Tamil Nadu, so CGST + SGST is expected, but IGST ₹18,000 was charged." Evidence: supplier GSTIN state code, place of supply, tax lines.
- **Citation:** the GST provision on intra-state vs inter-state supply, with the passage shown.
- **Three-way match:** PO-2026-0412 (score 0.97, quantity matches, price +2%); bank txn on 14 Oct (amount matches, reference partial).
- **Risk:** probability 0.81 with top drivers (tax split error, price 2.8× supplier median).
- **Decision buttons:** Approve / Reject / Needs fix, plus a note. Recorded with reviewer name and time.
- **Audit trail:** every step the agent took, with inputs and outputs.

Across all invoices: a review queue sorted by risk, and `docs/v1/results.md` with accuracy, ablation and calibration tables.

## 8. How InvoiceGuard is better, and where it is not

**Expected to be better.** These are hypotheses until `eval/` proves them; see section 9, point 4:
1. **One pipeline for pre-payment GST checks and three-way matching.** Indian tools do GST, global tools do matching; none found does both before payment in the open.
2. **Explanations that cite the rule.** No tool found cites the GST provision behind a flag.
3. **Rules check the AI.** Arithmetic and GSTIN checksum rules catch the number errors LLMs and OCR are known to make. That is a measured self-check, not a hope.
4. **Calibrated, explained risk.** A probability that means what it says (reliability curve, ECE), with top reasons, instead of an opaque score.
5. **Human-only approval, enforced in code,** with prompt-injection tests. This answers the "opaque autonomous AI" criticism aimed at Vic.ai.
6. **Honest, re-runnable benchmark** on GST invoices: per layout, noise level, error type, held-out error types and unseen suppliers. Nobody publishes this.
7. **Free and local.** Runs on Ollama on your own GPU; Claude is optional.

**Not better (say this in the README):**
- Trained and tested on **synthetic** data only. Commercial tools have seen millions of real invoices.
- No Tally/Zoho/ERP integration, no live GSTN/IRP checks, no real GSTR-2B. Commercial tools have these.
- Not a product: no accounts, no scale, no support.

**Ways to push it further (proposed, not yet in PLAN_v1.md):**
- **Add a vision-LLM extraction path** (send the invoice image straight to Claude or a local vision model) as a fourth variant in the extraction ablation: OCR + regex vs OCR + LLM vs vision LLM. This mirrors the paper's OCR-vs-LLM comparison on GST data.
- **Self-consistency check:** if extracted numbers fail the arithmetic rules, re-extract only those fields with the LLM, and report how many errors this fixes.
- **Report cost and latency per extraction variant** next to accuracy, as the paper does, so a reader can choose.
- **Simulated GSTR-2B check** (already a stretch goal), so the output matches what Indian accountants expect.

## 9. Response to the review of this research

| # | Criticism | Agree? | What changes |
|---|---|---|---|
| 1 | Thin sources: mostly vendor blogs, one paper | Yes | Section 10 adds public benchmarks (OmniDocBench, olmOCR-Bench, BFCL, MTEB) and papers. Most scores are still **self-reported by model makers**, so each is labelled with its evidence level |
| 2 | "Not disclosed" leaves the tech question half-answered | Partly | Commercial vendors don't publish this, and no outside research can fix it. Instead we compare against tools we **can** run: open models and cloud parsers |
| 3 | AWS/Azure/Google numbers come from a different test set | Yes | They are now context only, never put next to our numbers. The fix is our own **head-to-head on the same invoices** (section 10.6) |
| 4 | "Better" claims are untested | Yes | Section 8 now calls them hypotheses. Each one gets a metric in the eval (table below), and the README reports a failed hypothesis as honestly as a passed one |
| 5 | Missing practical angles | Yes | Added: a **phone-photo test set**, a **cost and latency table**, and a **CPU / free-tier mode** for users without a GPU (section 10.6) |

**Each hypothesis and how it gets tested:**

| Hypothesis | Proven if |
|---|---|
| H1. Rules catch extraction number errors | Share of extraction errors caught by the arithmetic and GSTIN rules (target: most numeric errors) |
| H2. ML adds value over rules alone | Ablation: PR-AUC and recall improve with each ML layer, on unseen suppliers |
| H3. The risk score is calibrated | ECE below a threshold set in advance (e.g. 0.05), plus a reliability curve |
| H4. Explanations are faithful | ≥ 90% of 40 hand-checked citations are correct and faithful |
| H5. The agent cannot approve | 100% of prompt-injection tests blocked |
| H6. It generalises beyond the generator | Recall on held-out error types and suppliers is reported. A large drop is published, not hidden |

## 10. Best free options for each part (benchmarks compared)

Checked 1 November 2026. **Evidence levels:** 🟢 independent or third-party benchmark · 🟡 model maker's own report · 🔴 single blog or anecdote. These scores change monthly, so re-check the leaderboards when you start.

### 10.1 Free compute available

| Option | What you get | Use it for |
|---|---|---|
| **Your RTX 4060 (8 GB)** | Always on, no quota | Daily development, PP-OCR, small LLMs (≤ 9B at 4-bit), embeddings, the demo |
| **Kaggle notebooks** | About 30 GPU-hours/week on T4 ×2 or P100 (16 GB each), 9–12 h sessions 🔴 (Kaggle no longer documents the exact quota; check your account) | **Batch eval runs**: OCR/VLM benchmarks over thousands of invoices, model training. The most reliable free GPU |
| **Google Colab (free)** | Usually a T4, limits not published, idle disconnects 🔴 | Quick experiments; backup for Kaggle |
| **Free LLM APIs** | Groq: e.g. gpt-oss-120b at 1,000 req/day 🟡. OpenRouter `:free` models: about 50 req/day 🟡. Gemini free tier: limits unclear in 2026, check AI Studio | Agent and explanations without paying; a strong-model comparison point |
| **Claude API (paid)** | Best quality, small cost | Final demo, and one comparison run |

**Plan for compute:** develop locally; run heavy evals in Kaggle notebooks (`eval/*.ipynb` that clone the repo and run the same scripts); keep a CPU-only path that works for anyone.

### 10.2 Classic OCR engines (text from image)

| Engine | Licence | Strengths | Weaknesses | Evidence |
|---|---|---|---|---|
| **PaddleOCR PP-OCRv5 / v6** | Apache 2.0 | Most accurate classic engine on messy text and symbols (₹, %, decimals); per-word confidence; big GPU speed-up; models are 1.5M–35M params | Slow on CPU (about 5 s/page in one test), heavier install | 🔴 blog tests; a handwriting study gave PP-OCRv5 21% exact match vs < 3% for Tesseract/EasyOCR |
| Tesseract 5.5 | Apache 2.0 | Fastest on CPU, tiny, everywhere | Weak on noise, rotation, symbols; no GPU benefit | 🔴 |
| EasyOCR | Apache 2.0 | Easy install, PyTorch | Slower than Tesseract, less accurate than PaddleOCR on invoices | 🔴 |
| Surya | GPL-3.0 code, model licence restrictions | Good layout + OCR, benefits from GPU | Licence limits commercial use | 🔴 |

**Best pick: PP-OCR (latest version)** as the primary classic OCR, with **Tesseract as the baseline** in the extraction table. This matches PLAN_v1.md.

### 10.3 Document-parsing VLMs (image → structured text/markdown)

These are the 2026 state of the art. Small vision-language models now beat Gemini and GPT on document parsing.

| Model | Size | Licence | OmniDocBench v1.6 | olmOCR-Bench | Runs on | Evidence |
|---|---|---|---|---|---|---|
| TeleOCR | 1.2B | Apache 2.0 | **96.91** | – | Transformers, llama.cpp (GGUF) | 🟡 new (Aug 2026), less tooling |
| OvisOCR2 | 0.8B | Apache 2.0 | 96.47 | – | vLLM | 🟡 |
| **PaddleOCR-VL-1.6** | 0.9B | Apache 2.0 | **96.34** | – | PaddleOCR toolkit or vLLM; NVIDIA says 8 GB is enough for RTX 40-series 🟡 | 🟡 paper (arXiv 2606.03264) |
| MinerU2.5-Pro | 1.2B | Apache 2.0 weights, toolkit has extra terms | 95.75 | – | VLM backend fits about 4–5 GB; hybrid backend ran out of memory on 8 GB 🔴 | 🟡 |
| GLM-OCR | 0.9B | MIT | 95.22 | – | **Ollama**, vLLM, SGLang | 🟡 |
| dots.ocr / dots.mocr | 3B | MIT | 90.77 (dots.ocr) | 83.9 (dots.mocr) | vLLM | 🟡 |
| DeepSeek-OCR 2 | 3B | Apache 2.0 | 90.25 | – | – | 🟡 |
| Chandra OCR 2 | 5.3B | Modified OpenRAIL-M | – | **85.8** | vLLM; Kaggle-sized GPU | 🟡 self-reported |
| olmOCR 2 | 7B | Apache 2.0 | – | 82.4 | Needs ≥ 12 GB → Kaggle | 🟡 |
| Marker | – | GPL code | – | 76.1 | CPU/GPU | 🟡 |
| Nanonets-OCR2 | 3B | – | – | 69.5 | GPU | 🟡 |
| *Gemini 3 Pro (closed)* | – | API | 92.91 | – | API | 🟡 |
| *GPT-5.2 (closed)* | – | API | 86.59 | – | API | 🟡 |

**Caveats:** OmniDocBench and olmOCR-Bench use different pages and scoring, so don't compare across columns. Both test papers, books and reports, **not invoices**, and scores drop on photographed pages (the first PaddleOCR-VL fell from about 92 to 72). Parsing a page into markdown is not the same as extracting invoice fields; we still need our field mapper.

**Best pick: PaddleOCR-VL-1.6.** It is in the top tier, 0.9B so it fits your 4060, Apache 2.0, and from the same PaddleOCR family as PP-OCR, so there is one toolkit. **Runner-up: GLM-OCR**, because it runs in Ollama next to the LLM, which makes setup easiest. TeleOCR scores highest but is two months old; add it to the eval if time allows.

### 10.4 LLMs for JSON extraction, explanations and the agent

| Option | Where | Strength | Evidence |
|---|---|---|---|
| **Qwen3.5-9B (Q4_K_M, about 5.6 GB)** | Local 4060 via Ollama | The usual best 8 GB pick; BFCL-v4 tool-calling 66.1 | 🟡 vendor score, several blogs agree |
| Qwen3 8B | Local | Solid all-rounder, less room for long context | 🔴 |
| Ministral 3 8B / Granite 4.2 8B | Local | Native function calling and JSON mode | 🔴 |
| Larger open models (14B–32B at 4-bit) | Kaggle T4 ×2 | Better JSON and tool use for batch eval | – |
| gpt-oss-120b | **Groq free API** | Strong reasoning and tool use at zero cost, rate-limited | 🟡 |
| Claude | Paid API | Best for the demo and the agent | – |

Some guides warn that **tool calling at 8B is unreliable** 🔴. Use Q4_K_M or higher (lower quantisation hurts tool calls first). PLAN_v1.md already keeps tool calls in code, with the LLM only writing text. Run the agent eval with local Qwen, Groq and Claude, and report all three.

### 10.5 Vision LLM for direct extraction (image → JSON, no OCR)

| Option | Where | Evidence |
|---|---|---|
| **Qwen2.5-VL-7B / Qwen3-VL (4B–8B)** | Kaggle; small variants locally | 🟡 A paper on financial documents got about 87% field accuracy with PaddleOCR + a classifier + Qwen2.5-VL-7B, beating large VLMs used alone (arXiv 2510.23066) |
| Claude / Gemini (vision) | API | 🔴 one blog: GPT-4o 88–89% and Gemini about 90% on invoice images |

Small (≤ 3B) general models did poorly on invoice extraction in one test 🔴, so 7B+ is the floor for this path. **UNIKIE-BENCH** (github.com/NEUIR/UNIKIE-BENCH) is an open key-information-extraction benchmark worth checking before choosing.

### 10.6 Embeddings for the GST guidance RAG

| Model | Size | Why | Evidence |
|---|---|---|---|
| **Qwen3-Embedding-0.6B** | 0.6B | Small, top-ranked open family on MTEB; reported to beat OpenAI's API model | 🟡 |
| bge-m3 | 568M | Dense + sparse + multi-vector in one model; good for exact legal terms like "Section 12" | 🟡 |
| bge-small-en | 33M | Tiny and CPU-fast fallback | 🟡 |

**Best pick: Qwen3-Embedding-0.6B**, with bge-m3 as the alternative. The corpus is small, so choose by measuring retrieval hit@3 on the 40 hand-checked findings rather than by leaderboard.

### 10.7 Recommended free stack

| Part | Pick | Fallback / baseline |
|---|---|---|
| Text PDFs | pdfplumber | PyMuPDF |
| Classic OCR | PP-OCR (latest) | Tesseract (baseline) |
| Document VLM | PaddleOCR-VL-1.6 | GLM-OCR (Ollama) |
| LLM (local) | Qwen3.5-9B Q4 via Ollama | Qwen3 8B |
| LLM (free cloud) | Groq gpt-oss-120b | OpenRouter free models |
| LLM (paid, demo) | Claude | – |
| Vision LLM | Qwen-VL 7B+ on Kaggle | Claude vision |
| Embeddings | Qwen3-Embedding-0.6B | bge-m3 |
| Heavy compute | Kaggle notebooks | Colab free |

### 10.8 Our head-to-head (the real answer to "which is best")

Public benchmarks don't test GST invoices, so the extraction eval runs **every candidate on the same invoices**:

| Variant | Runs on |
|---|---|
| A. Tesseract + regex | CPU |
| B. PP-OCR + field mapper | 4060 / CPU |
| C. PaddleOCR-VL-1.6 + field mapper | 4060 |
| D. B + local LLM fallback for low-confidence fields | 4060 |
| E. Vision LLM direct (Qwen-VL on Kaggle; Claude for one run) | Kaggle / API |
| F. Best variant + self-consistency re-check | – |

Reported per variant, split by layout, noise level and **test set**:
- **Field accuracy:** header fields, line items, and tax fields separately.
- **Latency:** p50 per page, and the hardware it ran on.
- **Cost:** ₹ per 1,000 invoices (₹0 for local).
- **Peak VRAM.**

**Test sets:**
- **Synthetic rendered:** the standard generated set.
- **Phone photos:** print about 100 synthetic invoices and photograph them with a phone (angles, shadows, creases). It is still synthetic data with no real company information, but it is real capture noise, and it answers the "too clean" criticism.
- **CPU-only mode:** reported separately for users without a GPU.

## Sources

- https://ai.icai.org/usecases_details.php?id=250
- https://ai.icai.org/usecases_details.php?id=254
- https://cleartax.in/s/ai-invoice-reconciliation
- https://gstzen.in/solutions/gst-reconciliation-software
- https://www.taxheal.com/new-gst-matching-offline-tool-to-match-gstr2b-with-purchase-register.html
- https://aiaccountant.com/blog/three-way-match-automation-gst
- https://tallysolutions.com/accounting/three-way-matching-accounts-payable/
- https://www.stampli.com/stampli-vs-vic-ai/
- https://www.vic.ai/news/vicai-transforms-approval-autonomous-approval-flows
- https://www.cpapracticeadvisor.com/?p=170422
- https://resources.rework.com/tools/ai-agents/best-ai-agents-for-accounts-payable-2026
- https://github.com/ayuxsh009/InvoxelAI
- https://pypi.org/project/gst-einvoice-mcp/
- https://huggingface.co/unnicr/invoice-reader-openvino
- https://dev.to/aneesh_hebbar_b79b2b92751/invosorter-27e
- https://invoicedataextraction.com/blog/invoice-dataset
- https://arxiv.org/pdf/2406.04493
- https://taxguru.in/?p=735103
- https://arxiv.org/html/2510.15727v1
- https://hackernoon.com/can-your-llm-handle-an-invoice-i-tested-5heres-the-truth
- https://invoicedataextraction.com/blog/aws-textract-vs-google-document-ai-vs-azure-document-intelligence
- https://www.docsumo.com/blog/best-invoice-ocr-software
- https://nanonets.com/vs/rossum
- https://www.g2.com/compare/nanonets-vs-vic-ai-vs-rossum
- https://www.gartner.com/reviews/product/cleartax-1064706734
- https://www.devdiscourse.com/article/technology/2219722-clear-launches-clear-capture-to-remove-inefficiencies-in-accounts-payable-process
- https://ghost.bitscale.ai/cleartax
- https://www.stampli.com/billy-the-bot-stamplis-ai-copilot/
- https://erpresearch.com/erp-add-ons/ap-automation/stampli-vs-vic-ai
- https://www.docsumo.com/blog/best-ocr-models
- https://invoicedataextraction.com/blog/ocr-benchmarks
- https://arxiv.org/pdf/2606.03264
- https://arxiv.org/html/2601.21957v1
- https://arxiv.org/html/2603.10910v1
- https://arxiv.org/pdf/2603.01840
- https://roboflow.com/blog/best-open-source-ocr-models
- https://github.com/WalidHadri-Iron/awesome-ocr-2026
- https://www.codesota.com/ocr/best-for-python
- https://dev.to/kaniel_outis/how-well-can-ocr-read-doctor-handwriting-in-2026-54hn
- https://gigagpu.com/?p=1852
- https://docs.nvidia.com/nim/ingestion/table-extraction/latest/support-matrix.html
- https://www.paddleocr.ai/v3.3.1/version3.x/pipeline_usage/PaddleOCR-VL.html
- https://nite07.com/posts/mineru-low-vram/
- https://arxiv.deeppaper.ai/papers/2510.23066v1
- https://www.codesota.com/guides/invoice-processing-vllm
- https://localllm.in/blog/best-local-llms-8gb-vram-2025
- https://www.promptquorum.com/power-local-llm/best-local-models-tool-calling-2026
- https://vdf.ai/blog/best-local-llm-by-vram/
- https://blog.premai.io/best-embedding-models-for-rag-2026-ranked-by-mteb-score-cost-and-self-hosting
- https://gpuperhour.com/blog/free-cloud-gpus-and-credits
- https://www.gmicloud.ai/en/blog/best-free-gpu-cloud-options-for-ai-startups-and-researchers
- https://benchlm.ai/md/free-tier.md
- https://blogs.novita.ai/free-llm-api-comparison-2026/
