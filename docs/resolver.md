# The LLM resolver (v2, Phase 4)

`src/invoiceguard/agent/` sends one invoice that the rules couldn't settle to Claude, lets the model read a few facts through read-only tools, and gets back a **proposal**: a status, the 2B rows, quoted evidence, a reason code and a confidence. Code checks the shape of every reply. Phase 5 adds the verifier, which checks the content. A person approves every payout. Demo, not tax advice.

```bash
uv run invoiceguard pilot                # cost guess for a 10-invoice pilot and full runs; calls nothing
uv run invoiceguard pilot --live         # the measured pilot (costs money: needs the Owner's go-ahead)
uv run invoiceguard evaluate             # replays saved replies; arms 2 and 3 say "not run" if none are saved
uv run invoiceguard evaluate --live      # fetches missing replies from the API and saves them (costs money)
```

Credentials for `--live` come from the environment, never from the code: `ant auth login`, or `ANTHROPIC_API_KEY` in `.env` (not committed). If the API refuses a call (no credit, a bad key, no network), the command prints one line and exits with code 3; replies saved before the failure stay saved.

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
- **Live runs are not repeatable** (current models don't accept a temperature setting). The cache is what makes the numbers repeatable.

## Cost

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

`tests/test_resolver.py` uses a scripted fake model, so no test needs a network or a key: the tool-then-answer path, replay from the cache with no backend, replay mode refusing to call on a miss, the cache key covering tool results, schema and model, six kinds of bad reply, odd stop reasons, running out of turns, every tool and data refusal, refused calls sent back as errors, the tax shortfall worked out by code, and the request the real adapter builds (with a stub client). `tests/test_evaluation.py` runs arms 2 and 3 end to end with a fake model and replays them.
