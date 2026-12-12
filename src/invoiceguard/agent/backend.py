"""The model behind the resolver, reduced to one call: `Backend.turn`.

`AnthropicBackend` calls the Claude Messages API. Tests use a scripted fake
that satisfies the same Protocol, so no test needs a network or a key.

Why the Messages API and not the Claude Agent SDK (a change from PLAN.md, Part
4.4 as first written): the Agent SDK runs the Claude Code harness, which ships
with built-in file, shell and web tools that would have to be switched off. With
the Messages API the model is offered the three read-only tools and nothing else,
so "it can't move money" is visible in one list (`tools.TOOL_DEFINITIONS`).
"""

from dataclasses import dataclass
from typing import Any, Protocol

from invoiceguard.domain import Record

# Stop reasons, as the API names them.
END_TURN = "end_turn"
TOOL_USE = "tool_use"
MAX_TOKENS = "max_tokens"
REFUSAL = "refusal"
# Ours, not the API's: the provider rejected a malformed tool call the model wrote.
BAD_TOOL_CALL = "bad_tool_call"


class ToolRequest(Record):
    id: str
    name: str
    arguments: dict[str, Any]


class Usage(Record):
    input_tokens: int = 0
    output_tokens: int = 0  # includes thinking tokens, which are billed as output

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
        )


class Turn(Record):
    """One model reply, in a form that can be cached and replayed."""

    stop_reason: str
    text: str  # the final JSON when stop_reason is end_turn, else usually ""
    tool_requests: list[ToolRequest]
    usage: Usage
    model: str
    api_calls: int = 1  # HTTP requests behind this reply (Groq's final answer takes 2)


@dataclass(frozen=True)
class Request:
    """Everything one call depends on. `history` is the normalised conversation."""

    model: str
    system: str
    prompt: str
    tools: list[dict[str, Any]]
    schema: dict[str, Any]
    history: list[dict[str, Any]]  # alternating turns and tool results, as plain JSON
    max_tokens: int
    effort: str


class Backend(Protocol):
    name: str

    def turn(self, request: Request, raw_assistant: list[Any]) -> tuple[Turn, Any]:
        """Return the reply and the backend's own record of it.

        `raw_assistant` holds that record for each earlier tool turn, in order;
        the tool results for turn i are `request.history[2 * i + 1]`.
        """
        ...


def tool_results(request: Request, turn_index: int) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = request.history[2 * turn_index + 1]["tool_results"]
    return results


def price_usd(usage: Usage, prices: tuple[float, float]) -> float:
    """Cost from token counts and (input, output) US dollars per million tokens."""
    per_input, per_output = prices
    return (usage.input_tokens * per_input + usage.output_tokens * per_output) / 1_000_000


class AnthropicBackend:
    """Claude through the official `anthropic` SDK. Reads credentials from the environment."""

    name = "anthropic"

    def __init__(self, api_key: str | None = None) -> None:
        import anthropic

        self._client = anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()

    def turn(self, request: Request, raw_assistant: list[Any]) -> tuple[Turn, Any]:
        messages: list[dict[str, Any]] = [{"role": "user", "content": request.prompt}]
        for i, content in enumerate(raw_assistant):
            messages.append({"role": "assistant", "content": content})  # thinking kept as is
            blocks = [{"type": "tool_result", **r} for r in tool_results(request, i)]
            messages.append({"role": "user", "content": blocks})
        response = self._client.messages.create(  # type: ignore[call-overload]
            model=request.model,
            max_tokens=request.max_tokens,
            system=request.system,
            tools=request.tools,
            messages=messages,
            output_config={
                "effort": request.effort,
                "format": {"type": "json_schema", "schema": request.schema},
            },
        )
        text = "".join(b.text for b in response.content if b.type == "text")
        tool_requests = [
            ToolRequest(id=b.id, name=b.name, arguments=dict(b.input))
            for b in response.content
            if b.type == "tool_use"
        ]
        usage = Usage(
            input_tokens=response.usage.input_tokens
            + (response.usage.cache_read_input_tokens or 0)
            + (response.usage.cache_creation_input_tokens or 0),
            output_tokens=response.usage.output_tokens,
        )
        turn = Turn(
            stop_reason=str(response.stop_reason),
            text=text,
            tool_requests=tool_requests,
            usage=usage,
            model=response.model,
        )
        return turn, response.content
