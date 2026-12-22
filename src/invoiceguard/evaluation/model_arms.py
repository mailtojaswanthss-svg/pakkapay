"""The model arms (PLAN.md, Part 6, arms 2 to 5).

- `llm_only`: every invoice goes to the model, which sees all of the supplier's
  2B rows. No matcher at all: how good is the model on its own?
- `rules_llm`: the matcher settles what it can; only its UNRESOLVED invoices go
  to the model, which sees the matcher's candidate rows. This is InvoiceGuard
  without the verifier, so comparing it with arm 4 shows what the verifier adds.
- `rules_llm_verified` (InvoiceGuard): arm 3 with the same replies, but every
  proposal goes through the verifier first. A proposal that fails any check is
  escalated with the failed codes. It makes no extra model calls.
- `strong_rules_llm_verified`: the rules-only arm decides first, fallbacks
  included, and only what it still can't settle goes to the model and the
  verifier. Same prompts as arm 4, for fewer invoices (added 22 Dec 2026).

Arms 2 and 3 take a valid proposal as it is. Code still does
the arithmetic: the policy table turns a status into an action and amounts, and a
tax shortfall is the invoice's tax minus the tax on the rows the model named. A
rejected reply is escalated with its reason.
"""

from collections import Counter
from dataclasses import dataclass, field

from invoiceguard.agent.proposal import to_invoice_status
from invoiceguard.agent.resolver import Outcome, Resolver
from invoiceguard.agent.tools import build_scope, supplier_rows
from invoiceguard.config import load_rate_table, load_state_codes
from invoiceguard.data_gen.files import BatchData
from invoiceguard.domain import InvoiceStatus, PurchaseInvoice, normalise_invoice_number
from invoiceguard.evaluation.arms import (
    ArmFn,
    ArmRun,
    LlmStats,
    ModelStep,
    matcher_only,
    rules_only,
)
from invoiceguard.matcher import BatchMatch, MatchResult
from invoiceguard.policy import Decision, decide, paid_so_far
from invoiceguard.settings import AppSettings
from invoiceguard.verifier import Context, Verification, context_for, verify

ARM_LLM_ONLY = "llm_only"
ARM_RULES_LLM = "rules_llm"
ARM_VERIFIED = "rules_llm_verified"
ARM_STRONG = "strong_rules_llm_verified"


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


def _step(outcome: Outcome, check: Verification | None = None) -> ModelStep:
    return ModelStep(
        invoice_id=outcome.invoice_id,
        model=outcome.model,
        prompt_hash=outcome.prompt_hash,
        cost_usd=outcome.cost_usd,
        input_tokens=outcome.usage.input_tokens,
        output_tokens=outcome.usage.output_tokens,
        tool_calls=len(outcome.tool_calls),
        raw_output=outcome.raw_output,
        rejected=outcome.rejected,
        verification=check,
    )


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


def _rules_llm(
    arm: str,
    resolver: Resolver,
    data: BatchData,
    match: BatchMatch,
    base: ArmRun,
    ctx: Context | None = None,
) -> ArmRun:
    """Arms 3 to 5: `base` decides first; the model gets only what it left UNRESOLVED.

    With a verifier context, every proposal is checked before it counts.
    """
    settled = {d.invoice_id: d for d in base.decisions if d.status is not InvoiceStatus.UNRESOLVED}
    invoices = {i.invoice_id: i for i in data.register}
    paid = paid_so_far(data.prior_payouts)
    tally = _Tally()
    decisions: list[Decision] = []
    accepted: set[str] = set()
    # Rows already matched in this batch: the base arm's settled decisions, then each
    # proposal the verifier accepts (in invoice-id order).
    taken = {r for d in settled.values() for r in d.row_ids}
    failures: Counter[str] = Counter()
    steps: list[ModelStep] = []
    for result in match.results:
        inv = invoices[result.invoice_id]
        if result.invoice_id in settled:
            decisions.append(settled[result.invoice_id])
            continue
        why = ", ".join(result.reasons)
        offered = _rows_for(result)
        outcome = resolver.resolve(build_scope(data, inv, offered), note=why)
        tally.outcomes.append(outcome)
        check = None
        if ctx is not None:
            check = verify(ctx, inv, outcome.proposal, offered, taken, outcome.rejected)
            failures.update(check.failed_codes)
        steps.append(_step(outcome, check))
        if check is not None and not check.passed:
            already = paid.get((inv.vendor_id, normalise_invoice_number(inv.invoice_number)), 0)
            note = "verifier: " + ", ".join(check.failed_codes)
            decisions.append(decide(inv, InvoiceStatus.UNRESOLVED, paid=already, note=note))
            continue
        decision, rows = model_decision(data, inv, outcome, paid)
        decisions.append(decision)
        accepted.update(rows)
        taken.update(rows)
    return ArmRun(
        arm=arm,
        batch=data.info.batch,
        decisions=tuple(decisions),
        unclaimed_row_ids=tuple(r for r in base.unclaimed_row_ids if r not in accepted),
        llm=tally.stats(),
        verified=len(tally.outcomes) if ctx is not None else 0,
        verifier_failures=tuple(sorted(failures.items())),
        steps=tuple(steps),
    )


def model_arms(resolver: Resolver) -> dict[str, ArmFn]:
    """Arms 2 to 5, bound to one resolver (its model, cache and live setting)."""
    rates, state_codes = load_rate_table(), load_state_codes()

    def llm_only(data: BatchData, match: BatchMatch, cfg: AppSettings) -> ArmRun:
        return _llm_only(resolver, data, match)

    def rules_llm(data: BatchData, match: BatchMatch, cfg: AppSettings) -> ArmRun:
        return _rules_llm(ARM_RULES_LLM, resolver, data, match, matcher_only(data, match, cfg))

    def verified(data: BatchData, match: BatchMatch, cfg: AppSettings) -> ArmRun:
        ctx = context_for(data, cfg, rates, state_codes)
        base = matcher_only(data, match, cfg)
        return _rules_llm(ARM_VERIFIED, resolver, data, match, base, ctx)

    def strong(data: BatchData, match: BatchMatch, cfg: AppSettings) -> ArmRun:
        ctx = context_for(data, cfg, rates, state_codes)
        base = rules_only(data, match, cfg)
        return _rules_llm(ARM_STRONG, resolver, data, match, base, ctx)

    return {
        ARM_LLM_ONLY: llm_only,
        ARM_RULES_LLM: rules_llm,
        ARM_VERIFIED: verified,
        ARM_STRONG: strong,
    }
