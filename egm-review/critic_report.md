# Stage 7: Critic review of PLAN.md (feature spec, lines 1-289), round 1

Reviewers ran in fresh contexts, in parallel:
- `egm-design`, against the feature-spec standard: completed, 3 blockers / 12 majors / 9 nits
- `egm-structural`, against the feature-spec standard: completed, 1 blocker / 9 majors / 9 nits
- `egm-style`: completed, 1 blocker / 9 majors / 11 nits

Duplicates are merged below. Each item lists the reviewer findings it covers (D = design, S = structural, W = style).
Notes marked **[Elephant]** add context the reviewers didn't have (current code). They are not reviewer findings.

**Round verdict:** not clean. There are 4 distinct blockers and 15 distinct majors.

---

## 🔴 Blockers

### C1. No "Alternatives considered" section (the standard's one explicit fail rule)
*From: D-B1, S-1. Lines 65-74, 127-152.*

**Problem:** Choices appear without the options that were rejected. Two choices reverse RESEARCH.md without a reason:
- GLM-OCR is ranked above PaddleOCR-VL.
- BGE-M3 is chosen over Qwen3-Embedding.

**Fix:** Add a "Part C2: Alternatives considered" table with these columns:
- Decision
- Options
- Chosen
- Why the others were rejected
- Revisit if

Cover at least these decisions:
- DB: SQLite vs Postgres
- Risk model: LightGBM vs logistic regression or isolation forest
- Orchestration: agent + MCP vs plain orchestrator
- UI: Next.js vs Streamlit
- Main extraction path: OCR + mapper vs vision LLM
- Embedding model
- Layout parser
- Approval: human approval vs agent approval
- Data: synthetic vs real
- Citations: retrieved vs templated

For head-to-heads still to be decided, name the deciding metric and the split it is measured on.

### C2. No risks or limits inside the spec
*From: D-B2, S-4. Lines 1-289; Parts K and L sit at lines 351-445.*

**Problem:** The spec states no failure modes, security posture or scale limits. Parts K and L come after the build plan, and Part L comes even after the progress log.

**Fix:** Move Parts K and L up so they sit right after Part G, or link to them from the spec. Add:
- **A threat model:**
  - Who can write the DB file?
  - Who can call the approve route?
  - What can the agent process reach?
  - What does cloud mode send out?
- **A limits list:**
  - single user, single machine
  - single-page invoices
  - one GPU model loaded at a time
  - GST cases that aren't handled

### C3. The self-check loop can hide real arithmetic errors
*From: D-B3. Lines 95-97, 120-121, 243.*

**Problem:** A field that fails arithmetic is re-extracted by the LLM. If the invoice really is wrong (an injected TOTAL_MISMATCH), one of two things happens:
- The LLM is pushed to "fix" the numbers until they add up.
- The invoice stops at `needs_human_extraction` and never produces a finding.

Either way, the recall measured on extracted fields becomes wrong.

**Fix:**
- The re-read transcribes what is printed and is never given the arithmetic target.
- If two readings agree, keep the value and let the rule fire.
- Send fields to a human only when the readings disagree.
- Log any value the self-check changes.
- Add a G2 metric: the share of genuine arithmetic errors masked by the self-check.

**[Elephant]** The self-check is not built yet, so this can be fixed in the design before any code is written.

### C4. Hypotheses can't be scored, but G4 locks them as targets
*From: W-1, S-9, D-M5. Lines 241-259, 288.*

**Problem:**
- H1 ("most") and H2 ("adds value") have no numbers.
- H6 passes just by being measured.
- "100% blocked" has no n, no attack categories and no definition.
- Several G2 measures have no target: Hit@3, ablation lift, price MAE, p95 latency.
- PO/bank matching has no measure at all.

**Fix:**
- Give H1, H2, H3 and H5 numeric pass lines, with confidence intervals.
- Restate H6 as a measurement.
- Define the injection suite: n, categories, and what counts as a pass.
- Add a matching-accuracy row.
- Give every G2 row either a target or "reported only".

---

## 🟡 Majors

### C5. Problem statement, goals and non-goals are missing
*From: S-2, S-3, D-M1. Lines 3-9, 212.*

**Problem:**
- Line 5 describes the solution, not the problem.
- Non-goals are listed only in RESEARCH §8. They include:
  - reverse charge
  - bills of supply
  - SEZ
  - credit and debit notes
  - multi-page invoices
  - IRN/QR
  - live GSTN
- The private set is mostly B2C, so FIELD_MISSING will fire on almost every invoice.

**Fix:**
- Add a "Problem" section of 3-5 sentences.
- Add "Goals and non-goals", with each goal linked to its measure and the minimum-version line marked.
- Add a B2C mode for the private set.

### C6. Part L changed the spec from outside it
*From: S-5, D-M10. Lines 102-114, 199, 249, 253-258.*

**Problem:** Part L introduced changes that the spec sections don't reflect:
- the agent's investigation job
- 150 explanations instead of 40
- the realism-gap table
- hard vs soft lift
- source URLs per rule

**Fix:** Move each change into its home section (B, E, F, G1-G3), and cut Part L down to a list of pointers.

### C7. Status line, disclaimer and A2 checklist are out of date
*From: S-6, D-N1, W-3, S-11. Lines 3, 5, 9, 56-63.*

**Problem:**
- The status says "waiting for approval", but the work has been approved and started.
- "All data is synthetic" is false now that the private set exists.
- The A2 checklist is all unchecked.
- "The stack review" has no link.

**Fix:**
- Make the status dated.
- Change the disclaimer to: "All *published* data is synthetic…"
- Tick the A2 items that are done, or move A2 to docs/setup.md.
- Link the stack review.

### C8. Dataset counts are out of date
*From: S-7, D-M10. Lines 198-199, 294.*

**Problem:** Line 198 says about 3,000 invoices at 20% errors, but the dataset now has 6,241 invoices at 23.9%. "3 layouts" should be 20.

**Fix:** Update the numbers and point to `docs/data.md`.

### C9. Splits aren't defined against the `split` values
*From: S-8, W-5, D-M7. Lines 171, 199, 213-216, 283.*

**Problem:**
- It isn't stated what goes into `test`.
- It isn't stated whether the held-out groups overlap.
- The phone-photo and private sets aren't placed in any split.
- Held-out layouts are used only by unseen suppliers, so the layout comparison mixes the supplier effect with the layout effect.

**Fix:**
- Add a split table: name, contents, n, used for.
- Compare seen vs unseen layouts within `test` only.
- State what H6 measures, and consider holding out one soft pattern.

### C10. Error taxonomy and the risk-model label aren't defined
*From: D-M6, S-19. Lines 105-106, 179-192, 201-202, 286.*

**Problem:**
- PRICE_ANOMALY is produced by a model, and PO/PAYMENT_MISMATCH by the matcher. Yet all three are called "hard errors that rules catch".
- The 6 soft labels have no matching finding codes.
- The LightGBM label is never stated.

**Fix:**
- Add a taxonomy table: injected type, detector (rule, matcher or model), expected code, held out or not.
- Define the model label.
- Limit the 95% recall target to exact-rule types.

### C11. The data model can't store what the pipeline produces
*From: D-M9, S-17, S-18. Lines 158-173.*

**Problem:**
- `matches` has a single `bank_txn_id`, so split payments can't be stored.
- There is no ship-to state and no invoice type.
- Findings record no version of the rules, rates or config.
- The status flow has no way out of `needs_human_extraction` or `needs_fix`.
- `invoices.status` and `approvals.status` can contradict each other.
- Money units aren't stated.

**Fix:**
- Add a `payment_matches` link table.
- Add `ship_to_state`, `invoice_type`, and `rules_version` / `rates_verified_on`.
- Write the status changes as a table, with one field named as the source of truth.

**[Elephant]** `supplier_gstin` and `po_number` already exist in `db/models.py`. Only the plan omits them.

### C12. The rate lookup and the "invoice date" rule are oversimplified
*From: D-M2. Lines 26, 136, 183.*

**Problem:**
- Some HSN codes have conditional rates, such as price bands for apparel and footwear.
- Time of supply is set by CGST Act Section 14, not simply by the invoice date.

**Fix:**
- Key the rate table by HSN prefix, optional condition, from-date and to-date.
- Add an "ambiguous → info" outcome.
- Label the invoice-date rule as a simplification until the CA confirms it.

### C13. The audit-log tamper claim is overstated
*From: D-M3. Lines 147, 170.*

**Problem:** Anyone who can write the SQLite file can rebuild the hash chain.

**Fix:** State the threat model. Anchor the head hash outside the DB, either in a committed or exported file or with an HMAC key. Reword line 170 to match.

### C14. "Agent can't approve" has no enforced boundary
*From: D-M4. Lines 5, 111-114, 145, 250, 257.*

**Problem:** Nothing stops the agent from approving except the absence of an approve tool. Missing pieces:
- no human credential on the approve route
- no read-only DB connection for the agent
- the `actor` field isn't set by the server

**Fix:** Specify all three, and test H5 against that boundary.

### C15. Selection rules for head-to-heads aren't defined
*From: W-4, S-19, comprehension. Lines 92, 133, 232.*

**Problem:** "Whichever wins" and "best of B-D" name no metric and no split. Line 133 reads like a fallback order.

**Fix:** For example, "highest header-field accuracy on `val`, ties broken by p95 latency".

### C16. 8 GB VRAM contention and latency aren't addressed
*From: D-M8. Lines 91-96, 108, 142, 237, 273.*

**Problem:** PaddleOCR, GLM-OCR, Qwen 9B and BGE-M3 can't all be loaded at once. Leaving out cold starts hides the cost of swapping models.

**Fix:**
- State which models stay loaded, and batch by stage.
- Report end-to-end latency including swaps.
- Report peak VRAM per stage.

### C17. GSTIN repair ambiguity, and the "14th character must be Z" rule
*From: D-M11. Lines 23, 181, 285.*

**Problem:**
- There's no tie rule when more than one repaired candidate is valid.
- Some registration types (such as TDS/TCS) don't use Z as the 14th character.

**Fix:**
- Repair only when exactly one candidate passes the checksum, state and PAN checks. Report the ambiguity rate.
- Downgrade "14th character not Z" to a warning, or document it as a B2B simplification.

**[Elephant]** The unique-candidate rule is already in `extraction/gstin_repair.py`, with repaired values capped at confidence 0.80. Only the plan text needs updating.

### C18. Positional line-item scoring makes errors cascade
*From: D-M12. Lines 272, 284.*

**Problem:** If one row is dropped, every row after it is scored as wrong.

**Fix:** Align predicted and true rows by description and amount. Report row-detection precision and recall separately from cell accuracy.

**[Elephant]** `evaluation/extraction.py:score_one` does score by position today. This is partly why image cell scores are low (48.6%), so the fix affects the measured numbers.

### C19. Writing issues
*From: W-2, W-6, W-7, W-8, W-9, W-10, S-14, D-N2.*

- **Self-praise to cut:** "rigorous", "Strongest point", "(the strongest part)".
- **Vague rules to make testable:** "no ship-to reason" and "far from supplier history".
- **"Faithful" is undefined.**
- **A target sits inside the G2 measures table:** "100% blocked".
- **Line 26 is overloaded:** move the rate history and verification status into a separate note, and reconcile it with the "9 codes verified" claim.
- **Mixed "you", "we" and impersonal voice:** use one throughout.

---

## 🟢 Nits (merged)

- **Headings:**
  - G1-G4 are bold text, not headings.
  - A stray `---` sits before G4.
  - There's no `---` before Part H.
  - Variant letters clash with RESEARCH §10.8.
- **Line 17:** promises learning times that the engineering table doesn't give.
- **Ranking and filler words:** "most important" (lines 19, 24); "honestly" (line 253); informal and defensive wording (lines 265, 59, 202, 46); garbled wording (line 41); wrong tense (line 141).
- **Line 140:** the price-model note sits in the risk-model row.
- **The local LLM has three names:** pick one.
- **Unlinked references:** FIELDWORK_GUIDE (line 136); CBIC sources (line 31).
- **Lines 226 and 267:** table header columns are empty.
- **Duplicate check:** limit it to one financial year.
- **Tolerance:** state the default, ₹1.
- **Image input for `qwen3.5:9b`:** unconfirmed.
- **ECE:** state the bins and the split.
- **Private-data guard:** it is path-based only; copying the files elsewhere bypasses it.
- **Local runs:** say how cost (₹) is calculated.
- **Test-split looks:** cap how many there are, or report all of them.
- **Vague qualifiers** (lines 134, 233, 237, 283).

---

## Traceability matrix

| Consolidated | Raw findings |
|---|---|
| C1 | D-B1, S-1 |
| C2 | D-B2, S-4 |
| C3 | D-B3 |
| C4 | W-1, S-9, D-M5 |
| C5 | S-2, S-3, D-M1 |
| C6 | S-5, D-M10 (part) |
| C7 | S-6, S-11, W-3, D-N1 |
| C8 | S-7, D-M10 (part) |
| C9 | S-8, W-5, D-M7 |
| C10 | D-M6, S-19 (part) |
| C11 | D-M9, S-17, S-18 |
| C12 | D-M2 |
| C13 | D-M3 |
| C14 | D-M4 |
| C15 | W-4, S-19 (part) |
| C16 | D-M8 |
| C17 | D-M11 |
| C18 | D-M12 |
| C19 | W-2, W-6, W-7, W-8, W-9, W-10, S-14, D-N2 |
| Nits | S-10, S-12, S-13, S-15, S-16, W-11 to W-21, D-N3 to D-N9 |
