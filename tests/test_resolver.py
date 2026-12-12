"""The LLM resolver, with a scripted fake model: no network, no key, no cost."""

import json
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import groq
import httpx
import pytest
from builders import PERIOD, V_IN, V_OUT, FakeClock, batch, fast_guard, invoice, row

from invoiceguard.agent.backend import (
    BAD_TOOL_CALL,
    END_TURN,
    MAX_TOKENS,
    REFUSAL,
    TOOL_USE,
    AnthropicBackend,
    Request,
    ToolRequest,
    Turn,
    Usage,
    price_usd,
)
from invoiceguard.agent.cache import CacheMiss, ReplyCache, request_key
from invoiceguard.agent.groq_backend import GroqBackend
from invoiceguard.agent.limits import CallGuard, LimitReached
from invoiceguard.agent.pilot import pick_pilot, rough_estimate
from invoiceguard.agent.proposal import (
    ProposedStatus,
    ResolverProposal,
    api_schema,
    to_invoice_status,
)
from invoiceguard.agent.resolver import Resolver
from invoiceguard.agent.tools import (
    GET_CANDIDATE_ROWS,
    GET_FILING_STATUS,
    GET_VENDOR,
    TOOL_DEFINITIONS,
    TOOL_NAMES,
    ToolBox,
    build_scope,
    supplier_rows,
)
from invoiceguard.config import load_settings, load_state_codes
from invoiceguard.domain import Action, InvoiceStatus
from invoiceguard.evaluation.model_arms import ARM_RULES_LLM, model_decision
from invoiceguard.matcher import match_batch
from invoiceguard.settings import ResolverSettings, UsageLimits

CFG = load_settings()
INV = invoice("i1", "INV-1")
DATA = batch([INV, invoice("i2", "INV-2")], [row("r1", "INV-1"), row("r9", "X-9", V_OUT)])
SCOPE = build_scope(DATA, INV, ["r1"])

Script = Callable[[Request], Turn]


def turn(stop: str, text: str = "", calls: list[tuple[str, dict[str, Any]]] | None = None) -> Turn:
    return Turn(
        stop_reason=stop,
        text=text,
        tool_requests=[
            ToolRequest(id=f"t{n}", name=name, arguments=args)
            for n, (name, args) in enumerate(calls or [])
        ],
        usage=Usage(input_tokens=1000, output_tokens=200),
        model="fake",
    )


def proposal_json(invoice_id: str = "i1", **changes: Any) -> str:
    body: dict[str, Any] = {
        "invoice_id": invoice_id,
        "proposed_status": "MATCHED",
        "matched_row_ids": ["r1"],
        "evidence": [
            {
                "field": "INVOICE_NUMBER",
                "invoice_value": "INV-1",
                "row_id": "r1",
                "row_value": "INV-1",
            }
        ],
        "reason_code": "EXACT_AGREEMENT",
        "confidence": 0.9,
    }
    body.update(changes)
    return json.dumps(body)


READ_ALL = [
    (GET_CANDIDATE_ROWS, {"invoice_id": "i1"}),
    (GET_FILING_STATUS, {"gstin": V_IN.gstin, "period": PERIOD}),
    (GET_VENDOR, {"vendor_id": V_IN.vendor_id}),
]


class FakeBackend:
    """Answers from a script: reply n of each conversation is script[n]."""

    name = "fake"

    def __init__(self, script: list[Turn] | Script) -> None:
        self.script = script
        self.calls = 0
        self.requests: list[Request] = []

    def turn(self, request: Request, raw_history: list[Any]) -> tuple[Turn, Any]:
        self.calls += 1
        self.requests.append(request)
        if callable(self.script):
            return self.script(request), None
        return self.script[len(request.history) // 2], None


LIMITS = CFG.resolver.providers[CFG.resolver.provider].limits


def make(tmp_path: Path, script: list[Turn] | Script, live: bool = True) -> Resolver:
    backend = FakeBackend(script) if live else None
    guard = fast_guard(LIMITS)
    return Resolver(CFG, ReplyCache(tmp_path / "cache"), backend=backend, live=live, guard=guard)


# --- the happy path, and replay from the cache ---------------------------------


def test_reads_with_tools_then_proposes(tmp_path: Path) -> None:
    resolver = make(tmp_path, [turn(TOOL_USE, calls=READ_ALL), turn(END_TURN, proposal_json())])
    out = resolver.resolve(SCOPE)
    assert out.rejected == "" and out.proposal is not None
    assert out.proposal.proposed_status is ProposedStatus.MATCHED
    assert [c.name for c in out.tool_calls] == list(TOOL_NAMES)
    assert all(c.allowed for c in out.tool_calls)
    assert out.turns == 2 and out.live_calls == 2
    assert out.usage == Usage(input_tokens=2000, output_tokens=400)
    assert out.cost_usd == pytest.approx(price_usd(out.usage, resolver.prices))


def test_replay_needs_no_backend_and_matches_the_live_run(tmp_path: Path) -> None:
    live = make(tmp_path, [turn(TOOL_USE, calls=READ_ALL), turn(END_TURN, proposal_json())])
    first = live.resolve(SCOPE)
    replay = make(tmp_path, [], live=False)
    again = replay.resolve(SCOPE)
    assert again.proposal == first.proposal and again.tool_calls == first.tool_calls
    assert again.live_calls == 0 and again.cost_usd == first.cost_usd
    assert replay.cache.hits == 2


def test_replay_mode_never_calls_the_api_on_a_miss(tmp_path: Path) -> None:
    with pytest.raises(CacheMiss):
        make(tmp_path, [], live=False).resolve(SCOPE)


def test_live_mode_fills_a_miss_and_then_hits(tmp_path: Path) -> None:
    script = [turn(TOOL_USE, calls=READ_ALL), turn(END_TURN, proposal_json())]
    resolver = make(tmp_path, script)
    resolver.resolve(SCOPE)
    backend = resolver.backend
    assert isinstance(backend, FakeBackend) and backend.calls == 2
    resolver.resolve(SCOPE)
    assert backend.calls == 2  # second time all from the cache


def test_cache_key_covers_tool_results_schema_and_model() -> None:
    base = Request("m", "sys", "p", TOOL_DEFINITIONS, api_schema(), [], 8000, "medium")
    key = request_key(base)
    other_result = Request(
        "m", "sys", "p", TOOL_DEFINITIONS, api_schema(), [{"tool_results": ["x"]}], 8000, "medium"
    )
    assert request_key(other_result) != key
    assert (
        request_key(Request("m2", "sys", "p", TOOL_DEFINITIONS, api_schema(), [], 8000, "medium"))
        != key
    )
    assert request_key(Request("m", "sys", "p", TOOL_DEFINITIONS, {}, [], 8000, "medium")) != key
    assert request_key(base) == key  # stable


# --- schema rejection ------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("not json", "schema"),
        (proposal_json(confidence=1.5), "schema"),
        (proposal_json(proposed_status="PAY_NOW"), "schema"),
        (proposal_json(note="free text is not allowed"), "schema"),
        (json.dumps({"invoice_id": "i1"}), "schema"),
        (proposal_json(invoice_id="i2"), "names another invoice"),
    ],
)
def test_bad_replies_are_rejected_not_guessed(tmp_path: Path, text: str, why: str) -> None:
    out = make(tmp_path, [turn(END_TURN, text)]).resolve(SCOPE)
    assert out.proposal is None and out.rejected.startswith(why)


@pytest.mark.parametrize(
    ("stop", "why"),
    [(REFUSAL, "model refused"), (MAX_TOKENS, "reply cut off"), ("pause_turn", "unexpected")],
)
def test_odd_stops_are_rejected(tmp_path: Path, stop: str, why: str) -> None:
    out = make(tmp_path, [turn(stop, proposal_json())]).resolve(SCOPE)
    assert out.proposal is None and out.rejected.startswith(why)


def test_a_model_that_never_answers_runs_out_of_turns(tmp_path: Path) -> None:
    def forever(request: Request) -> Turn:
        return turn(TOOL_USE, calls=READ_ALL[:1])

    out = make(tmp_path, forever).resolve(SCOPE)
    assert out.rejected == "too many turns" and out.turns == CFG.resolver.max_turns


def test_api_schema_drops_only_what_the_api_rejects() -> None:
    text = json.dumps(api_schema())
    assert "minimum" not in text and "maximum" not in text and '"title"' not in text
    for definition in api_schema()["$defs"].values():
        if definition.get("type") == "object":
            assert definition["additionalProperties"] is False
    assert api_schema()["additionalProperties"] is False
    # ...and the dropped bound is still checked locally
    with pytest.raises(ValueError):
        ResolverProposal.model_validate_json(proposal_json(confidence=-0.1))


# --- the tool allow-list ---------------------------------------------------------


def test_only_read_tools_are_offered() -> None:
    assert tuple(d["name"] for d in TOOL_DEFINITIONS) == TOOL_NAMES
    assert all(d["name"].startswith("get_") for d in TOOL_DEFINITIONS)
    assert all(d["strict"] is True for d in TOOL_DEFINITIONS)


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("create_payout", {"amount": "100"}),
        ("bash", {"command": "ls"}),
        (GET_CANDIDATE_ROWS, {"invoice_id": "i2"}),  # another invoice
        (GET_FILING_STATUS, {"gstin": V_OUT.gstin, "period": PERIOD}),  # another supplier
        (GET_FILING_STATUS, {"gstin": V_IN.gstin, "period": "2026-05"}),  # another period
        (GET_VENDOR, {"vendor_id": V_OUT.vendor_id}),  # another vendor
    ],
)
def test_calls_outside_the_allow_list_are_refused_and_logged(
    name: str, args: dict[str, str]
) -> None:
    box = ToolBox(SCOPE)
    text, is_error = box.call(name, args)
    assert is_error and text.startswith("refused")
    assert box.log[-1].name == name and box.log[-1].allowed is False


def test_the_model_sees_only_its_scope() -> None:
    box = ToolBox(SCOPE)
    rows = json.loads(box.call(GET_CANDIDATE_ROWS, {"invoice_id": "i1"})[0])
    assert [r["row_id"] for r in rows] == ["r1"]  # not r9, another supplier's row
    vendor = json.loads(box.call(GET_VENDOR, {"vendor_id": V_IN.vendor_id})[0])
    assert [i["invoice_id"] for i in vendor["other_invoices_in_books"]] == ["i2"]
    filing = json.loads(box.call(GET_FILING_STATUS, {"gstin": V_IN.gstin, "period": PERIOD})[0])
    assert filing["found"] == "true" and filing["run_date"] == "2026-05-20"


def test_a_refused_tool_call_goes_back_to_the_model_as_an_error(tmp_path: Path) -> None:
    resolver = make(
        tmp_path,
        [turn(TOOL_USE, calls=[("create_payout", {})]), turn(END_TURN, proposal_json())],
    )
    out = resolver.resolve(SCOPE)
    assert out.tool_calls[0].allowed is False
    backend = resolver.backend
    assert isinstance(backend, FakeBackend)
    sent = backend.requests[1].history[1]["tool_results"][0]
    assert sent["is_error"] is True and sent["content"].startswith("refused")


def test_supplier_rows_cover_both_gstins() -> None:
    wrong = invoice("i3", "INV-3", gstin=V_OUT.gstin)
    data = batch([wrong], [row("r1", "INV-1"), row("r9", "X-9", V_OUT)])
    assert supplier_rows(data, wrong) == ["r1", "r9"]


# --- from proposal to decision ---------------------------------------------------


def test_every_proposed_status_maps_to_a_policy_status() -> None:
    assert to_invoice_status(ProposedStatus.SPLIT_MATCH) is InvoiceStatus.MATCHED
    assert to_invoice_status(ProposedStatus.CANNOT_DECIDE) is InvoiceStatus.UNRESOLVED
    assert {to_invoice_status(s) for s in ProposedStatus} <= set(InvoiceStatus)


def test_tax_shortfall_is_worked_out_by_code(tmp_path: Path) -> None:
    short = row("r1", "INV-1", heads=(INV.cgst_paise - 50_000, INV.sgst_paise, 0))
    data = batch([INV], [short])
    text = proposal_json(proposed_status="TAX_MISMATCH", reason_code="TAX_SHORT_IN_2B")
    out = make(tmp_path, [turn(END_TURN, text)]).resolve(build_scope(data, INV, ["r1"]))
    decision, rows = model_decision(data, INV, out, {})
    assert decision.action is Action.RELEASE_WITH_GST_HOLD
    assert decision.hold_paise == 50_000 and rows == ("r1",)


def test_a_rejected_reply_is_escalated_with_its_reason(tmp_path: Path) -> None:
    out = make(tmp_path, [turn(END_TURN, "nope")]).resolve(SCOPE)
    decision, rows = model_decision(DATA, INV, out, {})
    assert decision.action is Action.ESCALATE and rows == ()
    assert decision.note.startswith("model reply rejected: schema")


# --- settings and the pre-spend estimate -----------------------------------------


def test_only_allowed_and_priced_models_are_used(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="not allowed"):
        Resolver(CFG, ReplyCache(tmp_path), provider="groq", model="claude-sonnet-5-5")
    with pytest.raises(ValueError, match="unknown provider"):
        Resolver(CFG, ReplyCache(tmp_path), provider="openai")
    bad = CFG.resolver.model_dump()
    bad["providers"]["groq"]["allowed_models"].append("unpriced-model")
    with pytest.raises(ValueError, match="has no price"):
        ResolverSettings.model_validate(bad)
    bad = CFG.resolver.model_dump()
    bad["providers"]["groq"]["model"] = "not-on-the-list"
    with pytest.raises(ValueError, match="not in allowed_models"):
        ResolverSettings.model_validate(bad)


def test_live_mode_needs_a_backend(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="backend"):
        Resolver(CFG, ReplyCache(tmp_path), live=True)


def test_pilot_takes_both_kinds_and_estimates_without_calling(tmp_path: Path) -> None:
    hard = invoice("i1", "INV-1")
    data = batch(
        [hard, invoice("i2", "INV-2"), invoice("i3", "INV-3")],
        [row("r1", "WXYZ-77"), row("r2", "INV-2"), row("r3", "INV-3")],
    )
    found = match_batch(data, CFG.matcher, load_state_codes())
    assert found.result_for("i1").status is InvoiceStatus.UNRESOLVED
    chosen = pick_pilot(data, found, 2)
    assert [i.invoice_id for i in chosen] == ["i1", "i2"]
    est = rough_estimate(data, found, CFG, ARM_RULES_LLM, "claude-haiku-5-5")
    assert est.invoices == 1 and est.input_tokens > 0 and est.cost_usd > 0
    assert est == rough_estimate(data, found, CFG, ARM_RULES_LLM, "claude-haiku-5-5")
    groq = rough_estimate(data, found, CFG, ARM_RULES_LLM, "openai/gpt-oss-20b", replies=3)
    assert groq.cost_usd == 0 and groq.input_tokens > est.input_tokens  # free, one more call


# --- the real adapter, with a stub client (no network) -----------------------------


VENDOR_ARGS = {"vendor_id": "V1"}


class _StubMessages:
    def __init__(self) -> None:
        self.kwargs: dict[str, Any] = {}

    def create(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        blocks = [
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(
                type="tool_use", id="toolu_1", name=GET_VENDOR, input={"vendor_id": "V1"}
            ),
        ]
        usage = SimpleNamespace(
            input_tokens=900,
            output_tokens=120,
            cache_read_input_tokens=100,
            cache_creation_input_tokens=None,
        )
        return SimpleNamespace(
            content=blocks, usage=usage, stop_reason="tool_use", model="claude-haiku-5-5"
        )


def test_anthropic_adapter_sends_schema_tools_and_effort() -> None:
    backend = AnthropicBackend(api_key="test-key-not-used")
    stub = _StubMessages()
    backend._client = SimpleNamespace(messages=stub)  # type: ignore[assignment]
    request = Request(
        "claude-haiku-5-5", "sys", "prompt", TOOL_DEFINITIONS, api_schema(), [], 8000, "medium"
    )
    reply, raw = backend.turn(request, [])
    sent = stub.kwargs
    assert sent["output_config"] == {
        "effort": "medium",
        "format": {"type": "json_schema", "schema": api_schema()},
    }
    assert sent["tools"] == TOOL_DEFINITIONS and sent["messages"][0]["content"] == "prompt"
    assert "temperature" not in sent and "tool_choice" not in sent
    assert reply.tool_requests == [
        ToolRequest(id="toolu_1", name=GET_VENDOR, arguments={"vendor_id": "V1"})
    ]
    assert reply.usage == Usage(input_tokens=1000, output_tokens=120)
    assert raw[0].type == "thinking"  # thinking blocks are kept to send back unchanged


# --- usage limits ------------------------------------------------------------------


def _limits(**changes: Any) -> UsageLimits:
    base = {
        "max_requests": 100,
        "max_tokens": 1_000_000,
        "max_cost_usd": 1.0,
        "requests_per_minute": 100,
        "tokens_per_minute": 0,
    }
    return UsageLimits(**(base | changes))


def test_the_request_limit_stops_the_run_before_sending(tmp_path: Path) -> None:
    script = [turn(TOOL_USE, calls=READ_ALL), turn(END_TURN, proposal_json())]
    resolver = make(tmp_path, script)
    resolver.guard = fast_guard(_limits(max_requests=2))  # room for one reply only
    with pytest.raises(LimitReached, match="request limit"):
        resolver.resolve(SCOPE)
    backend = resolver.backend
    assert isinstance(backend, FakeBackend) and backend.calls == 1  # the second was never sent


def test_the_spend_limit_stops_before_a_call_that_would_cross_it() -> None:
    guard = fast_guard(_limits(max_cost_usd=0.01))
    guard.before_call()
    guard.after_call(Usage(input_tokens=10, output_tokens=10), cost_usd=0.006)
    with pytest.raises(LimitReached, match="spend limit"):
        guard.before_call()  # 0.006 spent + about 0.006 next > 0.01


def test_the_token_limit_stops_the_run() -> None:
    guard = fast_guard(_limits(max_tokens=1500))
    guard.after_call(Usage(input_tokens=900, output_tokens=100), cost_usd=0)
    with pytest.raises(LimitReached, match="token limit"):
        guard.before_call()


def test_calls_are_paced_under_the_per_minute_limits() -> None:
    clock = FakeClock()
    guard = CallGuard(
        _limits(requests_per_minute=2, tokens_per_minute=2500), clock=clock, sleep=clock.sleep
    )
    for _ in range(2):
        guard.before_call()
        guard.after_call(Usage(input_tokens=1000, output_tokens=0), cost_usd=0)
    assert clock.slept == []
    guard.before_call()  # a third call in the same minute must wait
    assert clock.slept and clock.now >= 60
    assert "waiting for rate limits" in guard.summary()


def test_a_free_tier_never_spends() -> None:
    groq = CFG.resolver.providers["groq"]
    assert groq.limits.max_cost_usd == 0
    assert all(CFG.resolver.prices_usd_per_mtok[m] == (0.0, 0.0) for m in groq.allowed_models)


# --- the Groq adapter, with a stub client (no network) -------------------------------


def _choice(finish: str, content: str = "", calls: list[Any] | None = None) -> Any:
    message = SimpleNamespace(content=content, tool_calls=calls)
    usage = SimpleNamespace(prompt_tokens=500, completion_tokens=50)
    return SimpleNamespace(
        choices=[SimpleNamespace(finish_reason=finish, message=message)],
        usage=usage,
        model="openai/gpt-oss-20b",
    )


class _StubCompletions:
    def __init__(self, replies: list[Any]) -> None:
        self.replies = replies
        self.sent: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.sent.append(kwargs)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def _groq(replies: list[Any]) -> tuple[GroqBackend, _StubCompletions]:
    backend = GroqBackend(api_key="test-key-not-used")
    stub = _StubCompletions(replies)
    backend._client = SimpleNamespace(chat=SimpleNamespace(completions=stub))  # type: ignore[assignment]
    return backend, stub


GROQ_REQUEST = Request(
    "openai/gpt-oss-20b", "sys", "prompt", TOOL_DEFINITIONS, api_schema(), [], 8000, "medium"
)


def test_groq_tool_turn_sends_tools_and_no_schema() -> None:
    call = SimpleNamespace(
        id="call_1", function=SimpleNamespace(name=GET_VENDOR, arguments='{"vendor_id": "V1"}')
    )
    backend, stub = _groq([_choice("tool_calls", calls=[call])])
    reply, raw = backend.turn(GROQ_REQUEST, [])
    sent = stub.sent[0]
    assert [t["function"]["name"] for t in sent["tools"]] == list(TOOL_NAMES)
    assert "response_format" not in sent and sent["temperature"] == 0 and "seed" in sent
    assert sent["messages"][0] == {"role": "system", "content": "sys"}
    assert reply.stop_reason == TOOL_USE and reply.tool_requests[0].arguments == VENDOR_ARGS
    assert raw["tool_calls"][0]["id"] == "call_1"


def test_groq_answers_in_a_second_schema_only_call() -> None:
    backend, stub = _groq([_choice("stop", "done"), _choice("stop", proposal_json())])
    reply, _ = backend.turn(GROQ_REQUEST, [])
    final = stub.sent[1]
    assert "tools" not in final
    schema = final["response_format"]["json_schema"]
    assert schema["strict"] is True and "$ref" not in json.dumps(schema["schema"])
    assert reply.stop_reason == END_TURN and reply.api_calls == 2
    assert reply.usage == Usage(input_tokens=1000, output_tokens=100)
    assert ResolverProposal.model_validate_json(reply.text).invoice_id == "i1"


def test_groq_sends_earlier_tool_results_back() -> None:
    history = [{"turn": {}}, {"tool_results": [{"tool_use_id": "call_1", "content": "{}"}]}]
    request = Request(
        "openai/gpt-oss-20b", "sys", "p", TOOL_DEFINITIONS, api_schema(), history, 8000, "medium"
    )
    assistant = {"role": "assistant", "content": "", "tool_calls": []}
    backend, stub = _groq([_choice("length")])
    reply, _ = backend.turn(request, [assistant])
    assert stub.sent[0]["messages"][2:] == [
        assistant,
        {"role": "tool", "tool_call_id": "call_1", "content": "{}"},
    ]
    assert reply.stop_reason == MAX_TOKENS


def test_unreadable_groq_tool_arguments_become_empty_and_are_refused() -> None:
    bad = SimpleNamespace(id="c", function=SimpleNamespace(name=GET_VENDOR, arguments="{oops"))
    backend, _ = _groq([_choice("tool_calls", calls=[bad])])
    reply, _ = backend.turn(GROQ_REQUEST, [])
    assert reply.tool_requests[0].arguments == {}
    assert ToolBox(SCOPE).call(GET_VENDOR, {})[1] is True  # refused


def _groq_400(code: str, failed: str = "") -> groq.BadRequestError:
    response = httpx.Response(400, request=httpx.Request("POST", "https://api.groq.com"))
    body = {"error": {"message": "rejected", "code": code, "failed_generation": failed}}
    return groq.BadRequestError("rejected", response=response, body=body)


def test_groq_malformed_tool_call_escalates_the_invoice_not_the_run(tmp_path: Path) -> None:
    backend, _ = _groq([_groq_400("tool_use_failed")])
    reply, raw = backend.turn(GROQ_REQUEST, [])
    assert reply.stop_reason == BAD_TOOL_CALL and raw is None
    out = make(tmp_path, [reply]).resolve(SCOPE)
    assert out.proposal is None and out.rejected.startswith("malformed tool call")


def test_groq_other_400s_still_stop_the_run() -> None:
    backend, _ = _groq([_groq_400("invalid_api_key")])
    with pytest.raises(groq.BadRequestError):
        backend.turn(GROQ_REQUEST, [])


def test_groq_answer_that_breaks_the_schema_is_escalated(tmp_path: Path) -> None:
    bad = proposal_json().replace('"invoice_id"', '"invoice"', 1)
    backend, _ = _groq([_choice("stop", "done"), _groq_400("json_validate_failed", bad)])
    reply, _ = backend.turn(GROQ_REQUEST, [])
    assert reply.stop_reason == END_TURN and reply.text == bad and reply.api_calls == 2
    out = make(tmp_path, [reply]).resolve(SCOPE)
    assert out.proposal is None and out.rejected != ""
