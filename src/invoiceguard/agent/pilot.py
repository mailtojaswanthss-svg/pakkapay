"""Cost before spending (PLAN.md, Part 7, Phase 4 "done when").

1. `rough_estimate` needs no key and calls nothing. It builds the real prompts
   and tool results and turns characters into tokens with a stated, deliberately
   cautious rule. It is a guess with its assumptions printed next to it.
2. `pick_pilot` chooses the pilot invoices: half that the matcher leaves
   UNRESOLVED (what arm 3 sends) and half it settles (what only arm 2 sends), so
   both kinds get a measured cost per invoice.
3. A live pilot runs those few invoices through the resolver; its measured cost
   per invoice replaces the guess before any full run.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass

from invoiceguard.agent.proposal import api_schema
from invoiceguard.agent.resolver import Outcome, system_prompt, user_prompt
from invoiceguard.agent.tools import (
    GET_CANDIDATE_ROWS,
    GET_FILING_STATUS,
    GET_VENDOR,
    TOOL_DEFINITIONS,
    Scope,
    ToolBox,
    build_scope,
    supplier_rows,
)
from invoiceguard.data_gen.files import BatchData
from invoiceguard.domain import InvoiceStatus, PurchaseInvoice
from invoiceguard.matcher import BatchMatch
from invoiceguard.settings import AppSettings

# Assumptions behind the guess, printed with it. JSON and ids tokenise densely,
# so 3 characters a token is on the cautious side of the usual 3.5 to 4.
CHARS_PER_TOKEN = 3
TOOL_USE_OVERHEAD_TOKENS = 500  # the API's own tool-use instructions, per reply
REPLIES_PER_INVOICE = 2  # one reply asking for the tools, one answering
GROQ_REPLIES_PER_INVOICE = 3  # Groq answers in a separate schema-only call
TOOL_CALL_CHARS = 300  # the model's three tool requests, as text


@dataclass(frozen=True)
class Estimate:
    invoices: int
    input_tokens: int
    output_tokens: int
    cost_usd: float


def _scope_for(data: BatchData, match: BatchMatch, inv: PurchaseInvoice, arm: str) -> Scope:
    if arm == "llm_only":
        return build_scope(data, inv, supplier_rows(data, inv))
    result = match.result_for(inv.invoice_id)
    return build_scope(data, inv, [*result.row_ids, *(c.row_id for c in result.candidates)])


def replies_for(provider: str) -> int:
    return GROQ_REPLIES_PER_INVOICE if provider == "groq" else REPLIES_PER_INVOICE


def _input_tokens(scope: Scope, cfg: AppSettings, replies: int) -> int:
    fixed = (
        len(system_prompt(cfg)) + len(json.dumps(TOOL_DEFINITIONS)) + len(json.dumps(api_schema()))
    )
    base = fixed + len(user_prompt(scope, "matcher reasons"))
    box = ToolBox(scope)
    results = sum(
        len(box.call(name, args)[0])
        for name, args in (
            (GET_CANDIDATE_ROWS, {"invoice_id": scope.invoice.invoice_id}),
            (GET_FILING_STATUS, {"gstin": scope.vendor.gstin, "period": scope.return_period}),
            (GET_VENDOR, {"vendor_id": scope.vendor.vendor_id}),
        )
    )
    # Reply 1 reads the base; each later reply reads it again plus the calls and results.
    chars = replies * base + (replies - 1) * (TOOL_CALL_CHARS + results)
    return chars // CHARS_PER_TOKEN + replies * TOOL_USE_OVERHEAD_TOKENS


def arm_invoices(data: BatchData, match: BatchMatch, arm: str) -> list[PurchaseInvoice]:
    """The invoices an arm sends to the model, in a fixed order."""
    if arm == "llm_only":
        return sorted(data.register, key=lambda i: i.invoice_id)
    unresolved = {r.invoice_id for r in match.results if r.status is InvoiceStatus.UNRESOLVED}
    return [
        i for i in sorted(data.register, key=lambda i: i.invoice_id) if i.invoice_id in unresolved
    ]


def rough_estimate(
    data: BatchData,
    match: BatchMatch,
    cfg: AppSettings,
    arm: str,
    model: str,
    invoices: Sequence[PurchaseInvoice] | None = None,
    replies: int = REPLIES_PER_INVOICE,
) -> Estimate:
    chosen = list(invoices) if invoices is not None else arm_invoices(data, match, arm)
    tokens_in = sum(_input_tokens(_scope_for(data, match, i, arm), cfg, replies) for i in chosen)
    tokens_out = len(chosen) * cfg.resolver.estimate_output_tokens
    per_in, per_out = cfg.resolver.prices_usd_per_mtok[model]
    cost = (tokens_in * per_in + tokens_out * per_out) / 1_000_000
    return Estimate(len(chosen), tokens_in, tokens_out, cost)


def pick_pilot(data: BatchData, match: BatchMatch, n: int) -> list[PurchaseInvoice]:
    """Half rules-unresolved invoices, half settled ones, by invoice id."""
    unresolved = arm_invoices(data, match, "rules_llm")
    ids = {i.invoice_id for i in unresolved}
    settled = [i for i in arm_invoices(data, match, "llm_only") if i.invoice_id not in ids]
    half = n // 2
    return unresolved[: n - half] + settled[:half]


def per_invoice_cost(outcomes: Sequence[Outcome]) -> float:
    return sum(o.cost_usd for o in outcomes) / len(outcomes) if outcomes else 0.0
