"""The model arms with no verifier (PLAN.md, Part 6, arms 2 and 3).

- `llm_only`: every invoice goes to the model, which sees all of the supplier's
  2B rows. No matcher at all: how good is the model on its own?
- `rules_llm`: the matcher settles what it can; only its UNRESOLVED invoices go
  to the model, which sees the matcher's candidate rows. This is InvoiceGuard
  without the verifier, so comparing it with arm 4 shows what the verifier adds.

Both take a valid proposal as it is (there is no verifier yet). Code still does
the arithmetic: the policy table turns a status into an action and amounts, and a
tax shortfall is the invoice's tax minus the tax on the rows the model named. A
rejected reply is escalated with its reason.
"""

from dataclasses import dataclass, field

from invoiceguard.agent.proposal import to_invoice_status
from invoiceguard.agent.resolver import Outcome, Resolver
from invoiceguard.agent.tools import build_scope, supplier_rows
from invoiceguard.data_gen.files import BatchData
from invoiceguard.domain import InvoiceStatus, PurchaseInvoice, normalise_invoice_number
from invoiceguard.evaluation.arms import ArmFn, ArmRun, LlmStats
from invoiceguard.matcher import BatchMatch, MatchResult
from invoiceguard.policy import Decision, decide, paid_so_far
from invoiceguard.settings import AppSettings

ARM_LLM_ONLY = "llm_only"
ARM_RULES_LLM = "rules_llm"


@dataclass
class _Tally:
    outcomes: list[Outcome] = field(default_factory=list)

    def stats(self) -> LlmStats:
        o = self.outcomes
        return LlmStats(
            invoices=len(o),
            turns=sum(x.turns for x in o),
            live_calls=sum(x.live_calls for x in o),
            input_tokens=sum(x.usage.input_tokens for x in o),
            output_tokens=sum(x.usage.output_tokens for x in o),
            cost_usd=sum(x.cost_usd for x in o),
            tool_calls=sum(len(x.tool_calls) for x in o),
            tool_calls_refused=sum(1 for x in o for c in x.tool_calls if not c.allowed),
            rejected=sum(1 for x in o if x.proposal is None),
            confidence=tuple(
                (x.invoice_id, x.proposal.confidence) for x in o if x.proposal is not None
            ),
        )


def model_decision(
    data: BatchData, inv: PurchaseInvoice, outcome: Outcome, paid: dict[tuple[str, str], int]
) -> tuple[Decision, tuple[str, ...]]:
    """The policy's decision for one model outcome, and the rows it claims."""
    already = paid.get((inv.vendor_id, normalise_invoice_number(inv.invoice_number)), 0)
    p = outcome.proposal
    if p is None:
        note = f"model reply rejected: {outcome.rejected}"
        return decide(inv, InvoiceStatus.UNRESOLVED, paid=already, note=note), ()
    status = to_invoice_status(p.proposed_status)
    rows = tuple(dict.fromkeys(p.matched_row_ids))
    by_id = {r.row_id: r for r in data.gstr2b}
    rows_tax = sum(by_id[r].tax_paise for r in rows if r in by_id)
    tax_short = inv.tax_paise - rows_tax if status is InvoiceStatus.TAX_MISMATCH else 0
    note = f"model: {p.reason_code.value} (confidence {p.confidence:.2f})"
    decision = decide(inv, status, paid=already, tax_short_paise=tax_short, row_ids=rows, note=note)
    return decision, rows


def _llm_only(resolver: Resolver, data: BatchData, match: BatchMatch) -> ArmRun:
    paid = paid_so_far(data.prior_payouts)
    tally = _Tally()
    decisions: list[Decision] = []
    claimed: set[str] = set()
    for inv in sorted(data.register, key=lambda i: i.invoice_id):
        outcome = resolver.resolve(build_scope(data, inv, supplier_rows(data, inv)))
        tally.outcomes.append(outcome)
        decision, rows = model_decision(data, inv, outcome, paid)
        decisions.append(decision)
        claimed.update(rows)
    return ArmRun(
        arm=ARM_LLM_ONLY,
        batch=data.info.batch,
        decisions=tuple(decisions),
        unclaimed_row_ids=tuple(r.row_id for r in data.gstr2b if r.row_id not in claimed),
        llm=tally.stats(),
    )


def _rows_for(result: MatchResult) -> list[str]:
    return [*result.row_ids, *(c.row_id for c in result.candidates)]


def _rules_llm(resolver: Resolver, data: BatchData, match: BatchMatch) -> ArmRun:
    invoices = {i.invoice_id: i for i in data.register}
    paid = paid_so_far(data.prior_payouts)
    tally = _Tally()
    decisions: list[Decision] = []
    claimed: set[str] = set()
    for result in match.results:
        inv = invoices[result.invoice_id]
        if result.status is not InvoiceStatus.UNRESOLVED:
            already = paid.get((inv.vendor_id, normalise_invoice_number(inv.invoice_number)), 0)
            note = "matcher: " + ", ".join(result.reasons)
            decisions.append(
                decide(
                    inv,
                    result.status,
                    paid=already,
                    tax_short_paise=-result.tax_gap_paise,
                    row_ids=result.row_ids,
                    note=note,
                )
            )
            continue
        why = ", ".join(result.reasons)
        outcome = resolver.resolve(build_scope(data, inv, _rows_for(result)), note=why)
        tally.outcomes.append(outcome)
        decision, rows = model_decision(data, inv, outcome, paid)
        decisions.append(decision)
        claimed.update(rows)
    return ArmRun(
        arm=ARM_RULES_LLM,
        batch=data.info.batch,
        decisions=tuple(decisions),
        unclaimed_row_ids=tuple(r for r in match.unclaimed_row_ids if r not in claimed),
        llm=tally.stats(),
    )


def model_arms(resolver: Resolver) -> dict[str, ArmFn]:
    """Arms 2 and 3, bound to one resolver (its model, cache and live setting)."""

    def llm_only(data: BatchData, match: BatchMatch, cfg: AppSettings) -> ArmRun:
        return _llm_only(resolver, data, match)

    def rules_llm(data: BatchData, match: BatchMatch, cfg: AppSettings) -> ArmRun:
        return _rules_llm(resolver, data, match)

    return {ARM_LLM_ONLY: llm_only, ARM_RULES_LLM: rules_llm}
