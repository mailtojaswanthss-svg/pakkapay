"""Command line: `uv run invoiceguard --help`."""

import io
import sys
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

import anthropic
import groq
import typer

from invoiceguard.logging_setup import configure_logging

if TYPE_CHECKING:
    from invoiceguard.agent.resolver import Resolver
    from invoiceguard.books.load import Prepared
    from invoiceguard.settings import AppSettings

CACHE_DIR = Path("eval/llm_cache")
API_ERRORS = (
    anthropic.APIStatusError,
    anthropic.APIConnectionError,
    groq.APIStatusError,
    groq.APIConnectionError,
)

app = typer.Typer(
    help="InvoiceGuard: a verified payables agent for GST input tax credit.", no_args_is_help=True
)

STATUS_STYLE = {
    "ok": ("OK  ", typer.colors.GREEN),
    "warn": ("WARN", typer.colors.YELLOW),
    "fail": ("FAIL", typer.colors.RED),
}


@app.callback()
def main(verbose: bool = typer.Option(False, "--verbose", "-v", help="Debug logging")) -> None:
    configure_logging(verbose)
    for stream in (sys.stdout, sys.stderr):  # Windows can't write a rupee sign to a file or pipe
        if isinstance(stream, io.TextIOWrapper) and not stream.isatty():
            stream.reconfigure(encoding="utf-8")


@app.command()
def doctor() -> None:
    """Check that this machine is ready: Python, config, disk, Ollama, API keys."""
    from invoiceguard.doctor import run_checks

    checks = run_checks()
    width = max(len(c.name) for c in checks)
    for check in checks:
        label, colour = STATUS_STYLE[check.status]
        typer.secho(f"[{label}] ", fg=colour, nl=False)
        typer.echo(f"{check.name:<{width}}  {check.detail}")
    if any(c.status == "fail" for c in checks):
        raise typer.Exit(code=1)


@app.command()
def generate(
    out: Path = typer.Option(Path("data/synthetic/v2"), help="Output folder"),
    seed: int | None = typer.Option(None, help="Random seed (default: settings.yaml)"),
) -> None:
    """Generate the synthetic batches, their right answers and a manifest."""
    from invoiceguard.config import load_rate_table, load_settings
    from invoiceguard.data_gen.generate import generate_dataset

    cfg = load_settings().data_gen
    if seed is not None:
        cfg = cfg.model_copy(update={"seed": seed})
    manifest = generate_dataset(cfg, load_rate_table(), out)
    for batch, summary in manifest["batches"].items():
        role = "held out" if summary["heldout"] else "development"
        typer.echo(
            f"batch {batch} ({summary['return_period']}, {role}): "
            f"{summary['invoices']} invoices, {summary['gstr2b_rows']} GSTR-2B rows"
        )
    typer.echo(f"Wrote {out} (seed {manifest['seed']}); details in manifest.json")


@app.command()
def match(
    batch: int = typer.Option(..., help="Batch number to match"),
    data: Path = typer.Option(Path("data/synthetic/v2"), help="Dataset folder"),
    final: bool = typer.Option(False, "--final", help="Allow the held-out batch (final eval only)"),
) -> None:
    """Run the deterministic matcher on one batch and print how many invoices got each status."""
    from invoiceguard.config import load_settings, load_state_codes
    from invoiceguard.data_gen.files import load_batch
    from invoiceguard.matcher import match_batch

    batch_data = load_batch(data, batch)
    if batch_data.info.heldout and not final:
        typer.secho(
            f"Batch {batch} is held out for the final evaluation. Pass --final to run it.",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=2)
    result = match_batch(batch_data, load_settings().matcher, load_state_codes())
    counts = result.by_status()
    typer.echo(f"batch {batch}: {len(result.results)} invoices")
    for status, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        typer.echo(f"  {status:<22} {count}")
    typer.echo(f"  2B rows no invoice claimed: {len(result.unclaimed_row_ids)}")


@app.command()
def evaluate(
    data: Path = typer.Option(Path("data/synthetic/v2"), help="Dataset folder (made if missing)"),
    batches: str = typer.Option("", help="Comma-separated batches (default: all but held out)"),
    out: Path = typer.Option(Path("eval/report.md"), help="Where to write the report"),
    final: bool = typer.Option(False, "--final", help="Score the held-out batch (final run only)"),
    live: bool = typer.Option(False, "--live", help="Call the model on cache misses (costs)"),
    provider: str | None = typer.Option(None, help="groq or claude (default: settings.yaml)"),
    model: str | None = typer.Option(None, help="Model for arms 2 and 3 (default: the provider's)"),
    cache: Path = typer.Option(CACHE_DIR, help="Saved model replies"),
    arms: str = typer.Option("", help="Model arms to run, comma-separated (default: all)"),
    note: str = typer.Option("", help="A line to print at the top of the report"),
) -> None:
    """Score every arm built so far against the right answers and write eval/report.md.

    Arms 2 and 3 replay saved model replies; with no saved replies they are
    reported as not run. Nothing is sent to the API unless --live is given.
    """
    from invoiceguard.config import load_rate_table, load_settings
    from invoiceguard.data_gen.generate import generate_dataset
    from invoiceguard.evaluation.run import HeldOutRefused, run_info, write_report
    from invoiceguard.evaluation.run import evaluate as run_evaluation

    cfg = load_settings()
    if not (data / "manifest.json").exists():
        generate_dataset(cfg.data_gen, load_rate_table(), data)
        typer.echo(f"Generated the dataset in {data} (seed {cfg.data_gen.seed})")
    every = range(1, len(cfg.data_gen.periods) + 1)
    chosen = (
        [int(b) for b in batches.split(",")]
        if batches
        else [b for b in every if b != cfg.data_gen.heldout_batch or final]
    )
    resolver = _resolver(cfg, data, cache, live, model, provider)
    try:
        picked = [a.strip() for a in arms.split(",") if a.strip()] or None
        scores = run_evaluation(
            data, chosen, cfg, final=final, resolver=resolver, model_arm_names=picked
        )
    except API_ERRORS as err:
        _api_failed(err)
    except HeldOutRefused as err:
        typer.secho(f"Refused: {err}.", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from err
    write_report(scores, run_info(data, chosen, final, note), out)
    for s in scores:
        if s.not_run:
            typer.echo(f"{s.arm}: not run ({s.not_run})")
            continue
        typer.echo(f"{s.arm}: status right {s.status_correct}/{s.n}, escalated {s.escalated}")
    typer.echo(f"Wrote {out}")


def _api_failed(err: Exception) -> NoReturn:
    """One clear line instead of a traceback. Replies saved so far stay saved."""
    typer.secho(f"The API call failed: {err}", fg=typer.colors.RED, err=True)
    raise typer.Exit(code=3) from err


def _resolver(
    cfg: "AppSettings",
    data: Path,
    cache: Path,
    live: bool,
    model: str | None,
    provider: str | None,
) -> "Resolver":
    """A resolver that replays the cache, or (with live) may call the provider's API."""
    from invoiceguard.agent.backend import AnthropicBackend, Backend
    from invoiceguard.agent.cache import ReplyCache
    from invoiceguard.agent.groq_backend import GroqBackend
    from invoiceguard.agent.resolver import Resolver
    from invoiceguard.guards import assert_cloud_allowed
    from invoiceguard.settings import EnvSettings

    name = provider or cfg.resolver.provider
    backend: Backend | None = None
    if live:
        assert_cloud_allowed(data, name)  # data/private/ never goes to a cloud model
        env = EnvSettings()
        if name == "groq":
            if env.groq_api_key is None:
                typer.secho("Refused: GROQ_API_KEY is not set in .env.", fg="red", err=True)
                raise typer.Exit(code=2)
            backend = GroqBackend(env.groq_api_key.get_secret_value())
        else:
            key = env.anthropic_api_key
            backend = AnthropicBackend(key.get_secret_value() if key else None)
    try:
        return Resolver(
            cfg, ReplyCache(cache), backend=backend, live=live, model=model, provider=name
        )
    except ValueError as err:
        typer.secho(f"Refused: {err}.", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from err


@app.command()
def pilot(
    batch: int = typer.Option(1, help="Development batch to take the pilot invoices from"),
    data: Path = typer.Option(Path("data/synthetic/v2"), help="Dataset folder"),
    live: bool = typer.Option(False, "--live", help="Run the pilot against the API"),
    replay: bool = typer.Option(
        False, "--replay", help="Re-run the pilot from saved replies only (free, no key)"
    ),
    provider: str | None = typer.Option(None, help="groq or claude (default: settings.yaml)"),
    model: str | None = typer.Option(None, help="Model (default: the provider's)"),
    cache: Path = typer.Option(CACHE_DIR, help="Saved model replies"),
) -> None:
    """Estimate model cost before spending. With --live, run a small measured pilot.

    Each reply is also put through the verifier, as arm 4 would.
    """
    from invoiceguard.agent.cache import CacheMiss
    from invoiceguard.agent.limits import LimitReached
    from invoiceguard.agent.pilot import (
        arm_invoices,
        per_invoice_cost,
        pick_pilot,
        replies_for,
        rough_estimate,
    )
    from invoiceguard.agent.tools import build_scope, supplier_rows
    from invoiceguard.config import load_rate_table, load_settings, load_state_codes
    from invoiceguard.data_gen.files import load_batch
    from invoiceguard.matcher import match_batch
    from invoiceguard.verifier import context_for, verify

    cfg = load_settings()
    resolver = _resolver(cfg, data, cache, live, model, provider)
    limits = cfg.resolver.providers[resolver.provider].limits  # type: ignore[index]
    batch_data = load_batch(data, batch)
    if batch_data.info.heldout:
        typer.secho(f"Batch {batch} is held out; pilot on a development batch.", err=True)
        raise typer.Exit(code=2)
    found = match_batch(batch_data, cfg.matcher, load_state_codes())
    chosen = pick_pilot(batch_data, found, cfg.resolver.pilot_invoices)
    unresolved = {i.invoice_id for i in arm_invoices(batch_data, found, "rules_llm")}
    hard = [i for i in chosen if i.invoice_id in unresolved]
    easy = [i for i in chosen if i.invoice_id not in unresolved]
    replies = replies_for(resolver.provider)
    m = resolver.model
    guess = [
        rough_estimate(batch_data, found, cfg, "rules_llm", m, hard, replies),
        rough_estimate(batch_data, found, cfg, "llm_only", m, easy, replies),
    ]
    tokens = sum(g.input_tokens + g.output_tokens for g in guess)
    typer.echo(f"{resolver.provider} / {m}; pilot of {len(chosen)} invoices from batch {batch}.")
    typer.echo(
        f"Limits per run: {limits.max_requests} requests, {limits.max_tokens:,} tokens, "
        f"${limits.max_cost_usd:.2f}; paced to {limits.requests_per_minute} requests and "
        f"{limits.tokens_per_minute or 'unlimited'} tokens a minute."
    )
    typer.echo(
        f"Guess before spending: {tokens:,} tokens, about ${sum(g.cost_usd for g in guess):.4f}"
    )
    for arm in ("llm_only", "rules_llm"):
        est = rough_estimate(batch_data, found, cfg, arm, m, replies=replies)
        fits = "fits" if est.input_tokens + est.output_tokens <= limits.max_tokens else "too big"
        typer.echo(
            f"  full {arm} on batch {batch}: {est.invoices} invoices, "
            f"~{est.input_tokens + est.output_tokens:,} tokens ({fits} for one run), "
            f"~${est.cost_usd:.4f}"
        )
    if not live and not replay:
        typer.echo("No API call made. Run with --live once the Owner approves.")
        return
    ctx = context_for(batch_data, cfg, load_rate_table(), load_state_codes())
    passed = 0
    outcomes = {}
    for inv in chosen:
        result = found.result_for(inv.invoice_id)
        rows = (
            [*result.row_ids, *(c.row_id for c in result.candidates)]
            if inv.invoice_id in unresolved
            else supplier_rows(batch_data, inv)
        )
        try:
            outcome = resolver.resolve(build_scope(batch_data, inv, rows))
        except (LimitReached, CacheMiss) as err:
            typer.secho(f"Stopped: {err}. Replies so far are saved.", fg="yellow", err=True)
            break
        except API_ERRORS as err:
            _api_failed(err)
        outcomes[inv.invoice_id] = outcome
        verdict = outcome.proposal.proposed_status.value if outcome.proposal else outcome.rejected
        calls = sum(c.allowed for c in outcome.tool_calls)
        # Rows other invoices already settled; this invoice's own rows stay open.
        taken = {
            r
            for res in found.results
            if res.invoice_id != inv.invoice_id and res.status.value != "UNRESOLVED"
            for r in res.row_ids
        }
        check = verify(ctx, inv, outcome.proposal, rows, taken, outcome.rejected)
        if check.final_status.value == "UNRESOLVED" and check.passed:
            checked = "verifier: nothing to check (goes to a person)"
        elif check.passed:
            checked, passed = "verifier: pass", passed + 1
        else:
            checked = "verifier: " + ", ".join(check.failed_codes)
        typer.echo(
            f"  {inv.invoice_id}: {verdict}, {calls} tool calls, "
            f"{outcome.usage.input_tokens + outcome.usage.output_tokens:,} tokens, "
            f"${outcome.cost_usd:.5f}; {checked}"
        )
    typer.echo(f"Measured: {resolver.guard.summary()}")
    typer.echo(f"Verifier passed {passed} of {len(outcomes)} replies; the rest go to a person.")
    done = list(outcomes.values())
    if done:
        hard_cost = per_invoice_cost(
            [outcomes[i.invoice_id] for i in hard if i.invoice_id in outcomes]
        )
        easy_cost = per_invoice_cost(
            [outcomes[i.invoice_id] for i in easy if i.invoice_id in outcomes]
        )
        n_all = len(batch_data.register)
        typer.echo(
            f"  projected rules_llm on batch {batch}: ${hard_cost * len(unresolved):.4f}; "
            f"llm_only: ${hard_cost * len(unresolved) + easy_cost * (n_all - len(unresolved)):.4f}"
        )


@app.command("run")
def run_command(
    batch: int = typer.Option(..., help="Batch to decide"),
    arm: str = typer.Option(
        "strong_rules_llm_verified", help="Arm (default: arm 5, PLAN.md Part 6)"
    ),
    data: Path = typer.Option(Path("data/synthetic/v2"), help="Dataset folder"),
    db_url: str | None = typer.Option(None, help="Database URL (default: DATABASE_URL)"),
    cache: Path = typer.Option(CACHE_DIR, help="Saved model replies (replayed, never fetched)"),
    final: bool = typer.Option(False, "--final", help="Allow the held-out batch (final run only)"),
) -> None:
    """Decide one batch and record every step in the audit log, then verify the chain.

    Model arms only replay saved replies: this command never calls an API.
    Payouts are queued for a person; nothing is approved or paid here.
    """
    from invoiceguard.agent.cache import CacheMiss
    from invoiceguard.config import load_settings
    from invoiceguard.data_gen.files import load_batch
    from invoiceguard.db.migrate import upgrade_to_head
    from invoiceguard.db.session import make_engine, make_session_factory
    from invoiceguard.evaluation.arms import ARMS
    from invoiceguard.evaluation.model_arms import model_arms
    from invoiceguard.evaluation.run import HeldOutRefused
    from invoiceguard.pipeline import run_batch

    cfg = load_settings()
    if batch == cfg.data_gen.heldout_batch and not final:  # refuse before reading any of it
        typer.secho(
            f"Refused: batch {batch} is held out; only the final run reads it.", fg="red", err=True
        )
        raise typer.Exit(code=2)
    arms = dict(ARMS) | model_arms(_resolver(cfg, data, cache, False, None, None))
    if arm not in arms:
        typer.secho(f"Refused: unknown arm {arm!r}; one of {sorted(arms)}.", fg="red", err=True)
        raise typer.Exit(code=2)
    url = upgrade_to_head(db_url)
    factory = make_session_factory(make_engine(url))
    try:
        done = run_batch(factory, load_batch(data, batch), cfg, arm, arms[arm], final=final)
    except HeldOutRefused as err:
        typer.secho(f"Refused: {err}.", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from err
    except CacheMiss as err:
        typer.secho(
            f"Not run: {err}. Nothing was written. Save the replies first "
            "(evaluate --live), or use --arm rules_only.",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=2) from err
    actions = Counter(d.action.value for d in done.run.decisions)
    typer.echo(f"Batch {batch}, {arm}: {len(done.run.decisions)} invoices decided")
    for action, n in sorted(actions.items()):
        typer.echo(f"  {action}: {n}")
    typer.echo(f"Bound violations: {len(done.run.bound_violations)}")
    typer.echo(f"Wrote {done.events} audit events to {url}")
    typer.echo(f"Queued {done.queued} payouts for a person to approve")
    if not done.chain.ok:
        typer.secho(
            f"Audit chain BROKEN at event {done.chain.first_bad_id}: {done.chain.reason}",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=1)
    typer.echo(f"Audit chain verified: {done.chain.checked} events, no broken links")


@app.command("pay")
def pay_command(
    batch: int = typer.Option(..., help="Batch whose approved payouts to pay"),
    data: Path = typer.Option(Path("data/synthetic/v2"), help="Dataset folder"),
    db_url: str | None = typer.Option(None, help="Database URL (default: DATABASE_URL)"),
    gateway: str = typer.Option("simulated", help="simulated | razorpayx-test"),
    final: bool = typer.Option(False, "--final", help="Allow the held-out batch (final run only)"),
) -> None:
    """Pay what a person approved, once each; resume whatever an earlier run left.

    Bounds and the kill switch are re-checked right before every payout.
    `razorpayx-test` needs RazorpayX TEST keys in .env; live keys are refused.
    """
    from invoiceguard.config import load_settings
    from invoiceguard.data_gen.files import load_batch
    from invoiceguard.db.migrate import upgrade_to_head
    from invoiceguard.db.session import make_engine, make_session_factory
    from invoiceguard.guards import RealRecordsError, assert_made_up
    from invoiceguard.payouts.executor import execute_batch
    from invoiceguard.payouts.gateway import PayoutGateway
    from invoiceguard.payouts.ledger import SimulatedLedger
    from invoiceguard.payouts.razorpayx import NotConfigured, RazorpayXGateway
    from invoiceguard.policy import Rules

    try:
        assert_made_up(data, "no real bank is connected, so a payment here would not be real")
    except RealRecordsError as err:
        typer.secho(f"Refused: {err}.", fg="red", err=True)
        raise typer.Exit(code=2) from err
    cfg = load_settings()
    if batch == cfg.data_gen.heldout_batch and not final:
        typer.secho(
            f"Refused: batch {batch} is held out; only the final run reads it.", fg="red", err=True
        )
        raise typer.Exit(code=2)
    url = upgrade_to_head(db_url)
    factory = make_session_factory(make_engine(url))
    chosen: PayoutGateway
    if gateway == "simulated":
        chosen = SimulatedLedger(factory)
    elif gateway == "razorpayx-test":
        try:
            chosen = RazorpayXGateway.from_env(cfg.payouts)
        except NotConfigured as err:
            typer.secho(f"Not run: {err}. Nothing was paid.", fg="red", err=True)
            raise typer.Exit(code=2) from err
    else:
        typer.secho(f"Refused: unknown gateway {gateway!r}.", fg="red", err=True)
        raise typer.Exit(code=2)
    run = execute_batch(factory, chosen, load_batch(data, batch), Rules.from_settings(cfg))
    typer.echo(f"Batch {batch}, {run.gateway}: {sum(run.states.values())} approved payouts")
    for state, n in sorted(run.states.items()):
        typer.echo(f"  {state}: {n}")
    if run.stopped:
        typer.secho(f"Stopped early: {run.stopped}. Run again to resume.", fg="yellow")
    if run.chain is not None and not run.chain.ok:
        typer.secho(f"Audit chain BROKEN at event {run.chain.first_bad_id}", fg="red", err=True)
        raise typer.Exit(code=1)
    if run.chain is not None:
        typer.echo(f"Audit chain verified: {run.chain.checked} events")


@app.command("follow-up")
def follow_up_command(
    batch: int = typer.Option(..., help="A paid batch whose held GST to look at again"),
    data: Path = typer.Option(Path("data/synthetic/v2"), help="Dataset folder"),
    db_url: str | None = typer.Option(None, help="Database URL (default: DATABASE_URL)"),
) -> None:
    """Check held GST against next month's GSTR-2B (made up here, no API call).

    GST that has become safe is queued as a new batch (1 -> 101) for a person to
    approve. Nothing is approved or paid here.
    """
    from invoiceguard.config import load_settings
    from invoiceguard.db.migrate import upgrade_to_head
    from invoiceguard.db.session import make_engine, make_session_factory
    from invoiceguard.domain import format_rupees
    from invoiceguard.followup import NothingToFollowUp, run_follow_up
    from invoiceguard.guards import RealRecordsError

    cfg = load_settings()
    if batch == cfg.data_gen.heldout_batch:
        typer.secho(f"Refused: batch {batch} is held out.", fg="red", err=True)
        raise typer.Exit(code=2)
    factory = make_session_factory(make_engine(upgrade_to_head(db_url)))
    try:
        number, done = run_follow_up(factory, data, batch, cfg)
    except RealRecordsError as err:
        typer.secho(f"Refused: {err}.", fg="red", err=True)
        raise typer.Exit(code=2) from err
    except NothingToFollowUp as err:
        typer.secho(f"Nothing to do: {err}. Approve and pay the batch first.", fg="yellow")
        raise typer.Exit(code=2) from err
    released = sum(d.release_paise for d in done.run.decisions)
    held = sum(d.hold_paise for d in done.run.decisions)
    typer.echo(f"Batch {number}: {len(done.run.decisions)} invoices with held GST checked again")
    typer.echo(f"  now safe, waiting for a person: {done.queued} ({format_rupees(released)})")
    typer.echo(f"  still held: {format_rupees(held)}")
    if not done.chain.ok:
        typer.secho(f"Audit chain BROKEN at event {done.chain.first_bad_id}", fg="red", err=True)
        raise typer.Exit(code=1)


@app.command("add-user")
def add_user_command(
    name: str = typer.Option(..., help="The person's name, as the audit log will show it"),
    viewer: bool = typer.Option(False, "--viewer", help="May look but not decide"),
    db_url: str | None = typer.Option(None, help="Database URL (default: DATABASE_URL)"),
) -> None:
    """Make an account. The password is typed at a hidden prompt and stored only as a hash."""
    from invoiceguard.auth import NotAllowed, Role, add_user
    from invoiceguard.db.audit import write_atomically
    from invoiceguard.db.migrate import upgrade_to_head
    from invoiceguard.db.session import make_engine, make_session_factory

    password: str = typer.prompt("Password", hide_input=True, confirmation_prompt=True)
    role = Role.VIEWER if viewer else Role.APPROVER
    factory = make_session_factory(make_engine(upgrade_to_head(db_url)))
    try:
        write_atomically(factory, lambda s: add_user(s, name, role, password))
    except NotAllowed as err:
        typer.secho(f"Not made: {err}.", fg="red", err=True)
        raise typer.Exit(code=2) from err
    typer.echo(f"{name} can now sign in as {role.value}.")


@app.command("disable-user")
def disable_user_command(
    name: str = typer.Option(..., help="Whose account to block"),
    db_url: str | None = typer.Option(None, help="Database URL (default: DATABASE_URL)"),
) -> None:
    """Block an account and sign it out everywhere. Its past decisions stay in the log."""
    from invoiceguard.auth import NotAllowed, disable_user
    from invoiceguard.db.audit import write_atomically
    from invoiceguard.db.migrate import upgrade_to_head
    from invoiceguard.db.session import make_engine, make_session_factory

    factory = make_session_factory(make_engine(upgrade_to_head(db_url)))
    try:
        write_atomically(factory, lambda s: disable_user(s, name))
    except NotAllowed as err:
        typer.secho(f"Not changed: {err}.", fg="red", err=True)
        raise typer.Exit(code=2) from err
    typer.echo(f"{name} can no longer sign in.")


BOOKS = Path("data/private/books")


def _books_db(books: Path) -> str:
    import logging

    logging.getLogger("alembic").setLevel(logging.WARNING)  # set-up lines nobody needs here
    from invoiceguard.db.migrate import upgrade_to_head

    return upgrade_to_head(f"sqlite:///{(books.resolve() / 'pakkapay.db').as_posix()}")


def _private_folder(books: Path) -> None:
    from invoiceguard.guards import PRIVATE_DIR, is_private

    if not is_private(books):
        typer.secho(
            f"Refused: real books stay inside {PRIVATE_DIR}, which git ignores and which is "
            "never sent to an AI service.",
            fg="red",
            err=True,
        )
        raise typer.Exit(code=2)


@app.command("check-books")
def check_books_command(
    purchases: Path = typer.Option(..., exists=True, dir_okay=False, help="Purchase list, CSV"),
    gstr2b: list[Path] = typer.Option(
        ..., exists=True, dir_okay=False, help="GSTR-2B JSON from the GST portal (repeat for parts)"
    ),
    name: str = typer.Option(..., help="Your business's name"),
    paid: Path | None = typer.Option(None, exists=True, help="What you already paid, CSV"),
    on: str | None = typer.Option(None, help="Check date, like 25-05-2026 (default: today)"),
    books: Path = typer.Option(BOOKS, help="Where to keep the books, inside data/private"),
) -> None:
    """Check your own purchases against your own GSTR-2B, on this computer only.

    Plain rules decide; no AI model and no internet are used. Nothing is paid.
    """
    from datetime import date

    from invoiceguard.books import load, values
    from invoiceguard.books.answers import NOT_FILED, NOT_LISTED, NeedsAnswers
    from invoiceguard.books.gstr2b import BadFile
    from invoiceguard.config import load_settings
    from invoiceguard.db.session import make_engine, make_session_factory
    from invoiceguard.domain import format_rupees
    from invoiceguard.review_data import LEFT_OUT_FILE

    _private_folder(books)
    cfg = load_settings()
    try:
        as_of = values.day(on) if on else date.today()
        ready = load.prepare(
            books,
            name=name,
            purchases_file=purchases,
            gstr2b_files=gstr2b,
            payments_file=paid,
            as_of=as_of,
            heldout_batch=cfg.data_gen.heldout_batch,
        )
    except NeedsAnswers as ask:
        typer.secho("GSTR-2B does not say everything. Fill in the last column of:", fg="yellow")
        for path in ask.paths:
            typer.echo(f"  {path}")
        typer.echo(f"  suppliers: the day GSTR-3B was filed, or {NOT_FILED!r} (see the GST portal)")
        typer.echo(f"  credit notes: the invoice it reduces, or {NOT_LISTED!r} if not in your list")
        typer.echo("Then run this command again. Nothing was checked yet.")
        raise typer.Exit(code=2) from ask
    except ValueError as err:  # BadFile, or a bad --on date
        lead = "" if isinstance(err, BadFile) else "--on: "
        typer.secho(f"Not checked: {lead}{err}", fg="red", err=True)
        raise typer.Exit(code=2) from err

    done = load.save_and_check(
        books, ready, make_session_factory(make_engine(_books_db(books))), cfg
    )
    decisions = done.run.decisions
    info = ready.data.info
    batch = info.batch
    waiting = sum(d.release_paise for d in decisions)
    typer.echo(f"Batch {batch}: {len(decisions)} invoices checked against {info.return_period}")
    typer.echo(f"  waiting for your approval: {done.queued} ({format_rupees(waiting)})")
    typer.echo(f"  GST held: {format_rupees(sum(d.hold_paise for d in decisions))}")
    typer.echo(f"  stopped for a person: {sum(not d.release_paise for d in decisions)}")
    if ready.left_out:
        typer.secho(
            f"  not checked, needs a person: {len(ready.left_out)}, listed in "
            f"{books / f'batch_{batch}' / LEFT_OUT_FILE}",
            fg="yellow",
        )
    for note in _book_notes(ready, paid is None):
        typer.secho(f"Note: {note}", fg="yellow")
    if not done.chain.ok:
        typer.secho(f"Audit chain BROKEN at event {done.chain.first_bad_id}", fg="red", err=True)
        raise typer.Exit(code=1)
    typer.echo("See it: uv run invoiceguard open-books")


def _book_notes(ready: "Prepared", no_payments: bool) -> list[str]:
    notes = []
    if no_payments:
        notes.append("no --paid list was given, so invoices you already paid are not caught")
    if ready.ignored_payments:
        notes.append(f"{ready.ignored_payments} past payments are to suppliers not in this list")
    if ready.after_period:
        notes.append(f"{ready.after_period} invoices are newer than this GSTR-2B, so GST is held")
    if ready.rounded_off:
        notes.append(f"{ready.rounded_off} totals were rounded off; taxable + GST is used instead")
    if ready.not_read:
        parts = ", ".join(f"{k} ({n})" for k, n in sorted(ready.not_read.items()))
        notes.append(f"these GSTR-2B sections were not read: {parts}")
    return notes


@app.command("open-books")
def open_books_command(
    books: Path = typer.Option(BOOKS, help="The folder check-books used"),
    port: int = typer.Option(8000, help="Port to listen on"),
) -> None:
    """Open your own checked books in the browser, on this computer only."""
    import uvicorn

    from invoiceguard.api import create_app

    _private_folder(books)
    if not (books / "pakkapay.db").exists():
        typer.secho("Nothing to open yet. Run check-books first.", fg="yellow", err=True)
        raise typer.Exit(code=2)
    url = _books_db(books)
    typer.echo(
        f"First time? Make an account: uv run invoiceguard add-user --name You --db-url {url}"
    )
    typer.echo(f"PakkaPay: http://127.0.0.1:{port}")
    uvicorn.run(
        create_app(url, webhook_secret="", data_dir=books),
        host="127.0.0.1",
        port=port,
        log_level="warning",
    )


@app.command("demo")
def demo_command(
    host: str = typer.Option("127.0.0.1", help="Address to listen on"),
    port: int = typer.Option(8000, help="Port to listen on"),
    data: Path = typer.Option(Path("data/synthetic/v2"), help="Dataset folder (made if missing)"),
    cache: Path = typer.Option(CACHE_DIR, help="Saved model replies (replayed, never fetched)"),
    prepared: Path | None = typer.Option(None, help="Folder made earlier with --prepare"),
    prepare: Path | None = typer.Option(None, help="Only prepare the data into this new folder"),
) -> None:
    """Serve the public demo: made-up data and people, a private copy per visitor.

    Nothing is written to your own database, no API is called and nothing is paid.
    Hosts with little CPU prepare once, when the image is built, and start faster.
    """
    import tempfile

    import uvicorn

    from invoiceguard.api import create_app
    from invoiceguard.demo_site import DemoSite

    if prepare:
        prepare.mkdir(parents=True)
        _prepare_demo(prepare, data, cache)
        typer.echo(f"Prepared the demo in {prepare}")
        return
    with tempfile.TemporaryDirectory(prefix="pakkapay-", ignore_cleanup_errors=True) as folder:
        if prepared:
            records, seed = prepared / "records", prepared / "seed.db"
        else:
            typer.echo("Preparing the demo...")
            records, seed = _prepare_demo(Path(folder), data, cache)
        site = DemoSite(seed, Path(folder) / "copies")
        typer.echo(f"PakkaPay demo: http://{host}:{port}")
        uvicorn.run(
            create_app(webhook_secret="", data_dir=records, demo=site),
            host=host,
            port=port,
            log_level="warning",
        )


def _prepare_demo(folder: Path, data: Path, cache: Path) -> tuple[Path, Path]:
    import logging

    from invoiceguard.config import load_rate_table, load_settings
    from invoiceguard.data_gen.generate import generate_dataset
    from invoiceguard.demo_seed import build_seed
    from invoiceguard.evaluation.model_arms import ARM_STRONG, model_arms

    for name in ("httpx", "httpx2"):  # one line per set-up request otherwise
        logging.getLogger(name).setLevel(logging.WARNING)
    cfg = load_settings()
    if not (data / "manifest.json").exists():
        generate_dataset(cfg.data_gen, load_rate_table(), data)
    arm = model_arms(_resolver(cfg, data, cache, False, None, None))[ARM_STRONG]
    return build_seed(folder, data, cfg, ARM_STRONG, arm)


@app.command("demo-failure")
def demo_failure(
    data: Path = typer.Option(Path("data/synthetic/v2"), help="Dataset folder"),
    batch: int = typer.Option(1, help="Development batch to use"),
    approve: int = typer.Option(20, min=7, help="How many payouts the demo approves"),
    runs: int = typer.Option(100, help="Seeded runs that crash at random points"),
    work: Path | None = typer.Option(None, help="Folder for the demo databases (default: temp)"),
    report_path: Path = typer.Option(Path("eval/failure_demo.md"), "--report", help="Report file"),
) -> None:
    """Show payouts surviving an outage, a lost reply, the kill switch and random crashes.

    Runs on throwaway databases with the simulated ledger: nothing real is paid.
    Approvals go through the approval route, on behalf of the person running it.
    """
    import tempfile

    from invoiceguard.config import load_settings
    from invoiceguard.data_gen.files import load_batch
    from invoiceguard.payouts.demo import ChaosRun, report, run_demo

    cfg = load_settings()
    if batch == cfg.data_gen.heldout_batch:
        typer.secho(f"Refused: batch {batch} is held out.", fg="red", err=True)
        raise typer.Exit(code=2)
    folder = work or Path(tempfile.mkdtemp(prefix="invoiceguard-demo-"))
    folder.mkdir(parents=True, exist_ok=True)

    def tick(r: ChaosRun) -> None:
        if not (r.safe_every_time and r.finished):
            typer.secho(f"  seed {r.seed}: NOT SAFE ({', '.join(r.faults)})", fg="red")

    result = run_demo(
        folder, load_batch(data, batch), cfg, approve=approve, runs=runs, progress=tick
    )
    for sc in result.scenarios:
        typer.echo(f"\n{sc.name}: {'passed' if sc.passed else 'FAILED'}")
        for line in sc.story:
            typer.echo(f"  {line}")
    double = sum(r.final.double_paid for r in result.chaos)
    over = sum(r.final.overpaid for r in result.chaos)
    unsafe = sum(not (r.safe_every_time and r.finished) for r in result.chaos)
    typer.echo(
        f"\n{len(result.chaos)} random-crash runs: double payments {double}, "
        f"overpayments {over}, unsafe or unfinished runs {unsafe}"
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report(result), encoding="utf-8")
    typer.echo(f"Report: {report_path}  (databases in {folder})")
    if not result.passed:
        raise typer.Exit(code=1)


@app.command("migrate")
def migrate(
    db_url: str | None = typer.Option(None, help="Database URL (default: DATABASE_URL)"),
) -> None:
    """Create or upgrade the database schema to the latest migration."""
    from invoiceguard.db.migrate import upgrade_to_head

    typer.echo(f"Database at {upgrade_to_head(db_url)} is up to date.")


if __name__ == "__main__":
    app()
