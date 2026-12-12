"""Groq (free tier) behind the same `Backend` interface as Claude.

Groq can't combine tool calls with a JSON schema in one request
(console.groq.com/docs/structured-outputs). So one resolver turn is:
1. A request with the three read-only tools. If the model asks for tools, that
   is the turn.
2. When it stops asking, one more request with no tools and the proposal's
   schema in strict mode, so the final answer is constrained to the schema.
Both calls count towards the limits and the usage of the turn.

Groq accepts `temperature` and `seed`, so live runs are set to 0 and a fixed
seed: closer to repeatable than Claude, though still not guaranteed. The cache
is what makes the reported numbers repeatable.
"""

import json
from typing import Any

import groq

from invoiceguard.agent.backend import (
    BAD_TOOL_CALL,
    END_TURN,
    MAX_TOKENS,
    TOOL_USE,
    Request,
    ToolRequest,
    Turn,
    Usage,
    tool_results,
)

SEED = 2026
MAX_RETRIES = 5  # the SDK backs off and honours retry-after on 429
FINAL_INSTRUCTION = "Give your answer now as JSON matching the schema."
# Groq's codes for a reply it refused because the model broke the format: a bad reply,
# not an outage, so the invoice is escalated and the run goes on.
TOOL_USE_FAILED = "tool_use_failed"  # a tool call it could not parse
JSON_VALIDATE_FAILED = "json_validate_failed"  # a final answer that breaks the schema
_STOPS = {"tool_calls": TOOL_USE, "stop": END_TURN, "length": MAX_TOKENS}


def _openai_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["input_schema"],
            },
        }
        for t in tools
    ]


def _inline_refs(schema: dict[str, Any]) -> dict[str, Any]:
    """Replace each $ref with its definition, so the schema is one flat object."""
    defs = schema.get("$defs", {})

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                return walk(defs[node["$ref"].rsplit("/", 1)[-1]])
            return {k: walk(v) for k, v in node.items() if k != "$defs"}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node

    flat: dict[str, Any] = walk(schema)
    return flat


def _usage(response: Any) -> Usage:
    u = response.usage
    return Usage(input_tokens=u.prompt_tokens or 0, output_tokens=u.completion_tokens or 0)


class GroqBackend:
    name = "groq"

    def __init__(self, api_key: str | None = None) -> None:
        self._client = groq.Groq(api_key=api_key, max_retries=MAX_RETRIES)

    def _messages(self, request: Request, raw_assistant: list[Any]) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": request.system},
            {"role": "user", "content": request.prompt},
        ]
        for i, assistant in enumerate(raw_assistant):
            messages.append(assistant)
            messages += [
                {"role": "tool", "tool_call_id": r["tool_use_id"], "content": r["content"]}
                for r in tool_results(request, i)
            ]
        return messages

    def _create(self, request: Request, messages: list[dict[str, Any]], **extra: Any) -> Any:
        return self._client.chat.completions.create(
            model=request.model,
            messages=messages,  # type: ignore[arg-type]
            max_completion_tokens=request.max_tokens,
            temperature=0,
            seed=SEED,
            **extra,
        )

    def turn(self, request: Request, raw_assistant: list[Any]) -> tuple[Turn, Any]:
        messages = self._messages(request, raw_assistant)
        try:
            first = self._create(request, messages, tools=_openai_tools(request.tools))
        except groq.BadRequestError as exc:
            if _error_code(exc) != TOOL_USE_FAILED:
                raise
            # The model wrote a tool call Groq could not parse (seen live: a tool name
            # with chat-format tokens glued on). That is a bad reply, not an outage:
            # this invoice is escalated and the run goes on.
            bad = Turn(
                stop_reason=BAD_TOOL_CALL,
                text="",
                tool_requests=[],
                usage=Usage(),
                model=request.model,
            )
            return bad, None
        choice = first.choices[0]
        stop = _STOPS.get(choice.finish_reason, str(choice.finish_reason))
        usage = _usage(first)
        calls = choice.message.tool_calls or []
        if stop == TOOL_USE and calls:
            assistant = {
                "role": "assistant",
                "content": choice.message.content or "",
                "tool_calls": [
                    {
                        "id": c.id,
                        "type": "function",
                        "function": {"name": c.function.name, "arguments": c.function.arguments},
                    }
                    for c in calls
                ],
            }
            requests = [
                ToolRequest(id=c.id, name=c.function.name, arguments=_arguments(c)) for c in calls
            ]
            turn = Turn(
                stop_reason=TOOL_USE,
                text="",
                tool_requests=requests,
                usage=usage,
                model=first.model,
            )
            return turn, assistant
        if stop != END_TURN:
            return Turn(
                stop_reason=stop, text="", tool_requests=[], usage=usage, model=first.model
            ), None
        final_messages = [
            *messages,
            {"role": "assistant", "content": choice.message.content or ""},
            {"role": "user", "content": FINAL_INSTRUCTION},
        ]
        try:
            final = self._create(
                request,
                final_messages,
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": "resolver_proposal",
                        "strict": True,
                        "schema": _inline_refs(request.schema),
                    },
                },
            )
        except groq.BadRequestError as exc:
            if _error_code(exc) != JSON_VALIDATE_FAILED:
                raise
            # Groq checks the schema itself and refuses a reply that breaks it. That
            # reply goes to our own validation, which escalates it with the reason.
            rejected = Turn(
                stop_reason=END_TURN,
                text=_error_field(exc, "failed_generation"),
                tool_requests=[],
                usage=usage,
                model=request.model,
                api_calls=2,
            )
            return rejected, None
        f = final.choices[0]
        turn = Turn(
            stop_reason=_STOPS.get(f.finish_reason, str(f.finish_reason)),
            text=f.message.content or "",
            tool_requests=[],
            usage=usage + _usage(final),
            model=final.model,
            api_calls=2,
        )
        return turn, None


def _error_field(exc: groq.APIStatusError, field: str) -> str:
    """A field of Groq's error, whether the SDK kept the whole body or only its "error" part."""
    body = exc.body if isinstance(exc.body, dict) else {}
    inner = body.get("error", body)
    return str(inner.get(field, "")) if isinstance(inner, dict) else ""


def _error_code(exc: groq.APIStatusError) -> str:
    return _error_field(exc, "code")


def _arguments(call: Any) -> dict[str, Any]:
    """Tool arguments arrive as a JSON string; anything unreadable becomes {} (then refused)."""
    try:
        parsed = json.loads(call.function.arguments or "{}")
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}
