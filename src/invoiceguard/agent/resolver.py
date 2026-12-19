"""The LLM resolver: one invoice in, one checked proposal (or a refusal) out.

The loop, in plain steps:
1. Send the invoice and the three read-only tools.
2. While the model asks for tools, run them on this invoice's `Scope` and send
   the results back (at most `max_turns` replies).
3. Validate the final JSON with `ResolverProposal`. A reply that fails, names
   another invoice, is refused by the model, or runs out of turns becomes a
   rejection: the invoice is escalated, never guessed.

Replies come from the cache first. In replay mode (the default) a missing reply
raises `CacheMiss`, so nothing is ever sent to the API by accident. In live mode
a conversation that isn't fully cached is run again from its first turn, so the
model always sees a real conversation of its own (thinking blocks included).
"""

import json
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from invoiceguard.agent.backend import (
    BAD_TOOL_CALL,
    END_TURN,
    MAX_TOKENS,
    REFUSAL,
    TOOL_USE,
    Backend,
    Request,
    Turn,
    Usage,
    price_usd,
)
from invoiceguard.agent.cache import CacheMiss, ReplyCache, request_key
from invoiceguard.agent.limits import CallGuard
from invoiceguard.agent.proposal import ResolverProposal, api_schema
from invoiceguard.agent.tools import (
    TOOL_DEFINITIONS,
    Scope,
    ToolBox,
    ToolCall,
    describe_invoice,
)
from invoiceguard.settings import AppSettings

SYSTEM_TEMPLATE = """\
You reconcile one purchase invoice against India's GSTR-2B for an accounts payable team.
This is a demo on synthetic data, not tax advice. Your answer is a proposal: code checks
it and a person approves every payment.

Use the tools to read the candidate 2B rows, the supplier's filing status and the vendor
record, then answer with the JSON schema. Choose one status:
- MATCHED: one row is this invoice. Amounts may differ by up to Rs {tolerance} (rounding)
  and the date by up to {date_days} days. A row with the same amounts and date but a
  slightly different number is a typo of this invoice.
- SPLIT_MATCH: several rows from the supplier together add up to this invoice.
- CREDIT_NOTE_MATCH: the invoice's row is there and a credit note (doc_type CRN) whose
  original_invoice_number is this invoice reduces it.
- NOT_IN_2B: no row is this invoice.
- SUPPLIER_3B_NOT_FILED: the row is there but GSTR-3B was not filed by the run date.
- TAX_MISMATCH: the row is this invoice but its tax is lower by more than Rs {tolerance}.
- DUPLICATE: the vendor's books already hold this invoice number, or payments already
  made with this number cover the whole invoice.
- WRONG_GSTIN: the invoice's supplier GSTIN is not the vendor master's GSTIN.
- CANNOT_DECIDE: the evidence does not settle it. Prefer this to a guess.

Rules: matched_row_ids holds only row ids returned by get_candidate_rows. Each evidence
item quotes values exactly as the data shows them. confidence is your own estimate
between 0 and 1."""


def system_prompt(cfg: AppSettings) -> str:
    return SYSTEM_TEMPLATE.format(
        tolerance=cfg.matcher.amount_tolerance, date_days=cfg.matcher.date_tolerance_days
    )


def user_prompt(scope: Scope, note: str) -> str:
    lines = [
        "Invoice to resolve:",
        json.dumps(describe_invoice(scope.invoice), sort_keys=True, ensure_ascii=False),
        f"Return period: {scope.return_period}. Run date: {scope.as_of}.",
    ]
    if note:
        lines.append(f"Why the rules could not settle it: {note}.")
    return "\n".join(lines)


@dataclass
class Outcome:
    invoice_id: str
    proposal: ResolverProposal | None
    rejected: str  # "" when the proposal passed validation
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    cost_usd: float = 0.0
    turns: int = 0
    live_calls: int = 0
    model: str = ""
    prompt_hash: str = ""  # cache key of the first request: model, prompts, tools, schema
    raw_output: str = ""  # the final reply's text, as the model sent it


class Resolver:
    def __init__(
        self,
        cfg: AppSettings,
        cache: ReplyCache,
        backend: Backend | None = None,
        live: bool = False,
        model: str | None = None,
        provider: str | None = None,
        guard: CallGuard | None = None,
    ) -> None:
        self.cfg = cfg
        self.cache = cache
        self.backend = backend
        self.live = live
        self.provider = provider or cfg.resolver.provider
        if self.provider not in cfg.resolver.providers:
            raise ValueError(f"unknown provider {self.provider!r}")
        chosen = cfg.resolver.providers[self.provider]
        self.model = model or chosen.model
        if self.model not in chosen.allowed_models:
            raise ValueError(f"model {self.model!r} is not allowed for {self.provider}")
        if self.model not in cfg.resolver.prices_usd_per_mtok:
            raise ValueError(f"no price for {self.model!r} in settings.yaml resolver section")
        if live and backend is None:
            raise ValueError("live mode needs a backend")
        self.guard = guard or CallGuard(chosen.limits)
        self.prices = cfg.resolver.prices_usd_per_mtok[self.model]
        self.system = system_prompt(cfg)
        self.schema = api_schema()

    def resolve(self, scope: Scope, note: str = "") -> Outcome:
        try:
            return self._run(scope, note, from_cache=True)
        except CacheMiss:
            if not self.live:
                raise
        return self._run(scope, note, from_cache=False)

    def _run(self, scope: Scope, note: str, *, from_cache: bool) -> Outcome:
        tools = ToolBox(scope)
        prompt = user_prompt(scope, note)
        history: list[dict[str, Any]] = []
        raw: list[Any] = []  # the backend's own record of each assistant turn
        out = Outcome(
            invoice_id=scope.invoice.invoice_id, proposal=None, rejected="", model=self.model
        )
        turn: Turn | None = None
        for _ in range(self.cfg.resolver.max_turns):
            request = Request(
                model=self.model,
                system=self.system,
                prompt=prompt,
                tools=TOOL_DEFINITIONS,
                schema=self.schema,
                history=list(history),
                max_tokens=self.cfg.resolver.max_tokens,
                effort=self.cfg.resolver.effort,
            )
            turn, raw_content = self._turn(request, raw, from_cache, out)
            out.turns += 1
            out.usage = out.usage + turn.usage
            if turn.stop_reason != TOOL_USE or not turn.tool_requests:
                break
            results = []
            for req in turn.tool_requests:
                text, is_error = tools.call(req.name, req.arguments)
                results.append({"tool_use_id": req.id, "content": text, "is_error": is_error})
            dumped = turn.model_dump(mode="json", exclude={"usage", "model", "api_calls"})
            history.append({"turn": dumped})
            history.append({"tool_results": results})
            raw.append(raw_content)
        out.tool_calls = tools.log
        out.cost_usd = price_usd(out.usage, self.prices)
        out.raw_output = turn.text if turn is not None else ""
        out.proposal, out.rejected = _check(turn, scope.invoice.invoice_id)
        return out

    def _turn(
        self, request: Request, raw: list[Any], from_cache: bool, out: Outcome
    ) -> tuple[Turn, Any]:
        key = request_key(request)
        out.prompt_hash = out.prompt_hash or key
        if from_cache:
            cached = self.cache.get(key)
            if cached is None:
                raise CacheMiss(f"no saved reply for {out.invoice_id} (key {key[:12]})")
            return cached, None
        assert self.backend is not None
        self.guard.before_call()  # raises LimitReached before anything is sent
        turn, raw_content = self.backend.turn(request, raw)
        self.guard.after_call(turn.usage, price_usd(turn.usage, self.prices), turn.api_calls)
        out.live_calls += turn.api_calls
        self.cache.put(key, turn)
        return turn, raw_content


def _check(turn: Turn | None, invoice_id: str) -> tuple[ResolverProposal | None, str]:
    if turn is None:
        return None, "no reply"
    if turn.stop_reason == TOOL_USE:
        return None, "too many turns"
    if turn.stop_reason == REFUSAL:
        return None, "model refused"
    if turn.stop_reason == MAX_TOKENS:
        return None, "reply cut off (max_tokens)"
    if turn.stop_reason == BAD_TOOL_CALL:
        return None, "malformed tool call (rejected by the provider)"
    if turn.stop_reason != END_TURN:
        return None, f"unexpected stop: {turn.stop_reason}"
    try:
        proposal = ResolverProposal.model_validate_json(turn.text)
    except ValidationError as err:
        return None, f"schema: {err.error_count()} error(s)"
    if proposal.invoice_id != invoice_id:
        return None, "names another invoice"
    return proposal, ""
