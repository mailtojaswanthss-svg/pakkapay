# The LLM resolver (v2, Phase 4)

`src/invoiceguard/agent/` sends one invoice that the rules couldn't settle to a language model (Groq's free tier by default, or Claude), lets the model read a few facts through read-only tools, and gets back a **proposal**: a status, the 2B rows, quoted evidence, a reason code and a confidence. Code checks the shape of every reply, and the [verifier](verifier.md) checks its content. A person approves every payout. Demo, not tax advice.

```bash
uv run invoiceguard pilot                # cost guess for a 10-invoice pilot and full runs; calls nothing
uv run invoiceguard pilot --live         # the measured pilot (needs the Owner's go-ahead)
uv run invoiceguard pilot --replay       # the pilot again from saved replies, with the verifier's verdicts (free)
uv run invoiceguard pilot --provider claude   # same, with Claude instead of the default (groq)
uv run invoiceguard evaluate             # replays saved replies; arms 2 and 3 say "not run" if none are saved
uv run invoiceguard evaluate --live      # fetches missing replies from the API and saves them (costs money)
```

Credentials for `--live` come from the environment, never from the code: `GROQ_API_KEY` in `.env` for Groq (a free key from console.groq.com), and `ant auth login` or `ANTHROPIC_API_KEY` for Claude. `.env` is never committed. Without the key the command refuses before calling anything (exit code 2), and `invoiceguard doctor` warns. If the API refuses a call (no credit, a bad key, no network), the command prints one line and exits with code 3; replies saved before the failure stay saved.

## Providers, limits and restrictions

Two providers sit behind one interface (`agent/backend.py`): `groq` (default; free tier, `openai/gpt-oss-20b`) and `claude` (paid, `claude-haiku-5-5`). Everything after the reply (validation, scope checks, the verifier, the policy, human approval) is the same code for both, so swapping the model changes nothing about what is allowed.

**Hard limits per run** (`settings.yaml`, `resolver.providers.<name>.limits`, enforced by `agent/limits.py`). Each is checked **before** a call is sent; when one would be crossed the run stops with one line, and the replies already saved stay saved:

| Limit | Groq | Claude | Why |
|---|---|---|---|
| Requests per run | 90 | 1,000 | Groq refused our 101st request in a day on 22 Dec 2026 ("Limit 100"); we stop below that |
| Tokens per run | 180,000 | 3,000,000 | Groq's free tier allows 200,000 a day |
| Spend per run | $0.00 | $1.00 | Groq is free; any priced call would be refused |
| Requests a minute | 25 | 50 | Groq allows 30; we wait instead of getting a 429 |
| Tokens a minute | 7,000 | not paced | Groq allows 8,000 |

Groq's free limits (30 requests and 8,000 tokens a minute, 1,000 requests and 200,000 tokens a day for both gpt-oss models) are from console.groq.com/docs/rate-limits, checked 12 Dec 2026. **On 22 Dec 2026 the API enforced 100 requests a day on our account, not 1,000.** Check them again before relying on them.

**Restrictions:**
- **Only listed models.** Each provider has `allowed_models`; any other model is refused before the run starts, and every allowed model must have a price.
- **No private data to a cloud model.** Anything under `data/private/` is refused for both providers; only the synthetic batches are sent.
- **Keys from `.env` only,** never in code, logs or the cache. `doctor` says whether a key is set, never what it is.
- **Replay never touches the limits.** A saved reply costs nothing and is not counted.

**How a Groq reply works.** Groq can't combine tools and a JSON schema in one call, so a final answer takes two calls: the first offers the three tools; once the model stops asking for tools, a second call with no tools asks for the answer in the `ResolverProposal` schema (strict mode). Both calls count against the limits. `temperature=0` and a fixed seed make it as repeatable as Groq allows, but the cache is still what makes the numbers repeatable. The SDK retries a 429 up to 5 times.

**Guess before spending (Groq gpt-oss-20b, `invoiceguard pilot --provider groq` on 12 Dec 2026, no API call):** pilot about 92,787 tokens; arm 3 on batch 1 about 169,290 tokens (fits one run); arm 2 on batch 1 about 1,975,504 tokens, which is **too big for one free day**: the token limit stops it and the rest waits for the next day's run. Cost $0. These are guesses from character counts (3 replies per invoice assumed for Groq), not measurements.

**Measured, live pilot on Groq (12 Dec 2026):** 10 invoices from batch 1; status right on 7, escalated 3 (two malformed tool calls, one `CANNOT_DECIDE`), none wrong with a confident answer; about 18,000 tokens on the last run, $0. Ten invoices show the loop works; they are not an accuracy rate. Details in PLAN.md (Phase 4 log).

**When Groq refuses the model's own reply** (a tool call it can't parse, `tool_use_failed`, or a final answer that breaks the schema, `json_validate_failed`; both seen live), the invoice is escalated with the reason and the run goes on. Any other API error stops the run.

## How one invoice is resolved

1. **The prompt** holds the invoice (number, date, GSTIN, amounts), the return period, the run date and, in arm 3, the matcher's reasons. The system prompt explains the statuses and the ₹10 / 3-day tolerances from `settings.yaml`.
2. **The tools** are three read-only functions, all limited to this one invoice:

   | Tool | Answers with |
   |---|---|
   | `get_candidate_rows(invoice_id)` | The 2B rows this invoice may match (arm 3: the matcher's candidates; arm 2: every row from the supplier) |
   | `get_filing_status(gstin, period)` | When GSTR-1 and GSTR-3B were filed, and the run date |
   | `get_vendor(vendor_id)` | The vendor master, the vendor's other invoices in the books, and payments already made |

3. **The answer** must match the `ResolverProposal` JSON schema. The API is asked for that schema (`output_config.format`), and the reply is validated again in code with Pydantic.
4. **Anything odd is escalated, never guessed.** If the JSON fails validation, names another invoice, is refused by the model, is cut off, or the model is still asking for tools after 6 replies, the invoice goes to a person with the reason in its note.

## Why it can't move money

- **Tools:** the model is offered exactly three tools, and their names all start with `get_`. A call to any other name (say `create_payout`) is refused, logged, and sent back as an error. Tested.
- **Data:** each tool answers only from the invoice's scope. Another invoice, another supplier's GSTIN, another period or another vendor is refused and logged. Tested.
- **Amounts:** the model never states an amount to pay. The policy table turns a status into an action and amounts. The tax shortfall for `TAX_MISMATCH` is the invoice's tax minus the tax on the rows the model named, worked out by code.
- **Every call is logged** (`ToolCall`: name, arguments, allowed or refused, result).

**Why the Messages API, not the Claude Agent SDK** (a change from the first plan): the Agent SDK runs the Claude Code harness, which comes with file, shell and web tools that would have to be switched off. With the Messages API the model is offered only the three tools in `tools.TOOL_DEFINITIONS`, so "it can't move money" can be checked by reading one list.

## The reply cache (reproducible without a key)

- Each reply is saved under `eval/llm_cache/` with a sha256 key over the model, system prompt, user prompt, tool definitions, output schema, reply limit, effort and the conversation so far (which holds every tool result). Change any of them and the key changes, so a stale reply is never reused.
- **Replay is the default.** A missing reply raises `CacheMiss`; nothing is sent to the API by accident. With `--live`, an invoice whose conversation isn't fully saved is run again from its first turn, so the model always sees a real conversation of its own.
- The data is synthetic, so the cache is committed. A reviewer can re-run every model number with no API key and at no cost.
- **Live runs are not repeatable** (current Claude models don't accept a temperature setting; Groq takes temperature 0 and a seed but doesn't promise identical replies). The cache is what makes the numbers repeatable.

## Cost (Claude)

- Prices (US dollars per million tokens, input and output) are in `settings.yaml`, from Anthropic's model table: Claude Haiku 5.5 $0.10 / $0.50, Claude Sonnet 5.5 $2.00 / $10.00. Check them before spending.
- Each saved reply keeps its token counts, so a replay reports what the replies cost when they were fetched.
- **The pre-spend guess** (`invoiceguard pilot`, no flag) builds the real prompts and tool results and assumes: 3 characters a token (cautious for JSON), 2 replies per invoice, 500 tokens of API tool-use overhead per reply, and 1,500 output tokens per invoice (thinking plus JSON). It is a guess, printed with its assumptions. The live pilot replaces it with a measurement.

**Guess before spending (Claude Haiku 5.5, measured by `invoiceguard pilot` on 12 Dec 2026, no API call):**

| Run | Invoices | Guessed cost |
|---|---|---|
| Pilot (batch 1: 5 rules-unresolved + 5 settled) | 10 | about $0.0124 |
| Arm 3, rules + LLM, batch 1 / batch 2 | 19 / 18 | about $0.0232 / $0.0220 |
| Arm 2, LLM only, batch 1 / batch 2 | 200 / 200 | about $0.2535 / $0.2551 |

These are guesses, not measurements. Thinking can make the output much longer than assumed, which is what the live pilot is for.

## Confidence

The model reports a confidence between 0 and 1. It is **not calibrated** until the report's calibration table (status right per confidence band) says so. Any threshold is set on batch 2 only (PLAN.md, Part 0 #11).

## Tests

`tests/test_resolver.py` uses a scripted fake model, so no test needs a network or a key: the tool-then-answer path, replay from the cache with no backend, replay mode refusing to call on a miss, the cache key covering tool results, schema and model, six kinds of bad reply, odd stop reasons, running out of turns, every tool and data refusal, refused calls sent back as errors, the tax shortfall worked out by code, and the request the real adapter builds (with a stub client). The limits have their own tests: the request, token and spend limits stop a run before anything is sent, pacing waits (with a fake clock), the free tier never spends, and only allowed, priced models run. The Groq adapter is tested with a stub client: tools on the first call and no schema, a schema-only second call, tool results sent back, and bad tool arguments refused. `tests/test_evaluation.py` runs arms 2 and 3 end to end with a fake model and replays them.
