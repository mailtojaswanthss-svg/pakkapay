# Stage 8: Intermediate zoom-out review of PLAN.md

Reviewer: egm-zoom-out, fresh context. It read PLAN.md, the Stage 5-7 reports, README and RESEARCH §4-9.

**Verdict:** No blockers in the plan itself, but the review process carries a scope risk.
- PLAN.md still describes the full stack: the MCP agent, two-model RAG and the price model.
- Stage 5 proposed cutting all three, but no decision has been recorded.
- About a third of the Stage 7 fixes harden parts that are probably going away.
- Applying Stages 6 and 7 in full would add more than 10 sections to a plan whose real problem is too much scope.

So decide the scope first, then apply only the fixes that still matter.

## 1. Worth doing (cheap, and they protect the core claim)

| Sev | Ref | Why it's worth it | How to keep it small |
|---|---|---|---|
| Major | C3 | The self-check would quietly corrupt recall on extracted fields, the headline metric. | The re-read never sees the arithmetic target. Log every changed value. Add one metric for errors the self-check masked. |
| Major | C4, Comp-4, M7 | H1, H2 and H6 can't be scored. | Give H1 and H2 numbers. Restate H6 as a measurement. Mark H4 and H5 as add-ons ("not run" if cut). Other G2 rows become "reported only". |
| Major | C4 matching | The three-way match is a headline claim with no measure. | Add one row: PO and payment top-1 accuracy on `test`. |
| Major | C10, Comp-11 | Without this, H2 means nothing. | One taxonomy table, plus one sentence defining the LightGBM label. |
| Major | C9, Comp-3 | Unclear splits are the main way leakage claims fail. | One split table. Compare layouts within `test` only. |
| Major | C18, S5-M6 | Positional scoring partly explains the 48.6% image cell score. | Align rows before scoring. Make fixing image line items the first task of week 3. |
| Major | S5-M4, M5 | Real dead ends in the data model. | Add `payment_matches`. Keep labels out of the operational DB. Use one status field. |
| Nit | C15 | Head-to-heads have no decision rule. | One sentence each: the metric and the split. |
| Nit | C17 | The tie rule is already in the code. | One sentence. Call "14th character must be Z" a B2B simplification. |

## 2. Over-engineered, or bloats scope

| Sev | Ref | Problem | Do this instead |
|---|---|---|---|
| Major | C1 | A 10-row alternatives table as a blocker is too strict for a solo prototype. | Downgrade to major. Keep 4-5 rows: layout parser, orchestration, citations, price detection, risk model. |
| Major | C13 | HMAC or external anchoring is security theatre for a local, single-user tool. | Reword: "detects accidental or casual edits; not tamper-proof against someone with write access to the file". |
| Major | C14 | Moot if the agent becomes a deterministic function. Auth on localhost is YAGNI. | `actor` is set by the server, and only the human route can write `approved`. |
| Major | C2 | A formal threat model and moving Parts K and L is low value. | One short "Limits and trust assumptions" paragraph. |
| Major | Part L | 150 explanations, a 50-case agent evaluation and injection categories grow the optional add-ons. | Delete them. Explanation checks become: the cited passage exists, and every number in the text appears in the evidence. |
| Nit | C16 | Mostly moot once BGE-M3 is dropped. | One sentence: load one model at a time, batch by stage, and include model swaps in latency. |
| Nit | C12 | Legal detail the generator doesn't exercise. | Label the invoice-date rule as a simplification, and add an "ambiguous → info" outcome. |
| Nit | C11 extras | `invoice_type` and `ship_to_state` are only needed if a rule uses them. | Either drop "no ship-to reason" or add `ship_to_state`. The G4 commit hash already does the job of `rules_version`. |
| Nit | C5 | The B2C mode, ₹ cost for local runs, and a cap on test-split looks are weeds. | One flag to exclude buyer-GSTIN and PO rules on the private set. |

## 3. Still missing at the big-picture level

- **Major: the scope decision isn't recorded.** Parts B, C, G2, G3, H, I and L still describe the old scope.
- **Major: no re-plan after week 2.** Image line items are weak, and the plan doesn't say what moves out of weeks 3-6 to make room.
- **Major: doc-polishing risk.** There are about 50 suggested edits. Time-box the PLAN rewrite to about half a day.
- **Nit: numbers are copied into several places.** That is why they contradict each other. Make `docs/data.md` and `docs/results/` the single source, and consider moving the progress log out of PLAN.md.

## 4. Prioritised changes (max 10)

1. **Decide and record the scope cut.** The MCP agent becomes `build_review_brief`, RAG becomes `config/citations.yaml`, and the price model becomes a median-ratio rule. Delete the Part L expansions.
2. **Fix the self-check design (C3).**
3. **Tighten pre-registration with a dated G4 note:**
   - numeric H1 and H2, and H6 as a measurement;
   - minimum-version vs add-on hypotheses;
   - a matching-accuracy row;
   - an image line-item target, or "reported only".
4. **Add the error-taxonomy table** and the LightGBM label definition.
5. **Add the split table**, and compare layouts within `test`.
6. **Add a week-2 log entry.** Add row alignment, make fixing image line items the first week-3 task, and re-baseline weeks 3-6.
7. **Fix the data model:** add `payment_matches`, keep labels out of the operational DB, and use a single status field.
8. **Add a short Problem / Goals / Non-goals / Limits section.**
9. **Add a 4-5 row alternatives table** with the head-to-head decision rules.
10. **Do one reconciliation pass:**
    - the status line and the disclaimer;
    - stale counts;
    - the folder tree, rewritten as a package list;
    - a note on the GSTIN tie rule;
    - numbers pointing to `docs/data.md` and `docs/results/`.

**Skip:**
- HMAC or external hash anchoring
- auth on the approve route
- a read-only DB connection for the agent
- the conditional rate table
- a model-swap manager
- injection-suite categories
- 150 explanations
- the 50-case agent evaluation
- reorganising Parts K and L
