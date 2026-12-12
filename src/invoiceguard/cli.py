"""Command line: `uv run invoiceguard --help`."""

from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

import anthropic
import typer

from invoiceguard.logging_setup import configure_logging

if TYPE_CHECKING:
    from invoiceguard.agent.resolver import Resolver
    from invoiceguard.settings import AppSettings

CACHE_DIR = Path("eval/llm_cache")
API_ERRORS = (anthropic.APIStatusError, anthropic.APIConnectionError)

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
    model: str | None = typer.Option(None, help="Model for arms 2 and 3 (default: settings.yaml)"),
    cache: Path = typer.Option(CACHE_DIR, help="Saved model replies"),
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
    resolver = _resolver(cfg, data, cache, live, model)
    try:
        scores = run_evaluation(data, chosen, cfg, final=final, resolver=resolver)
    except API_ERRORS as err:
        _api_failed(err)
    except HeldOutRefused as err:
        typer.secho(f"Refused: {err}.", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from err
    write_report(scores, run_info(data, chosen, final), out)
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
    cfg: "AppSettings", data: Path, cache: Path, live: bool, model: str | None
) -> "Resolver":
    """A resolver that replays the cache, or (with live) may call the API."""
    from invoiceguard.agent.backend import AnthropicBackend
    from invoiceguard.agent.cache import ReplyCache
    from invoiceguard.agent.resolver import Resolver
    from invoiceguard.guards import assert_cloud_allowed
    from invoiceguard.settings import EnvSettings

    backend = None
    if live:
        assert_cloud_allowed(data, "claude")  # data/private/ never goes to a cloud model
        key = EnvSettings().anthropic_api_key
        backend = AnthropicBackend(key.get_secret_value() if key else None)
    try:
        return Resolver(cfg, ReplyCache(cache), backend=backend, live=live, model=model)
    except ValueError as err:
        typer.secho(f"Refused: {err}.", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from err


@app.command()
def pilot(
    batch: int = typer.Option(1, help="Development batch to take the pilot invoices from"),
    data: Path = typer.Option(Path("data/synthetic/v2"), help="Dataset folder"),
    live: bool = typer.Option(False, "--live", help="Run the pilot against the API (costs)"),
    model: str | None = typer.Option(None, help="Model (default: settings.yaml)"),
    cache: Path = typer.Option(CACHE_DIR, help="Saved model replies"),
) -> None:
    """Estimate model cost before spending. With --live, run a small measured pilot."""
    from invoiceguard.agent.pilot import (
        arm_invoices,
        per_invoice_cost,
        pick_pilot,
        rough_estimate,
    )
    from invoiceguard.agent.tools import build_scope, supplier_rows
    from invoiceguard.config import load_settings, load_state_codes
    from invoiceguard.data_gen.files import load_batch
    from invoiceguard.matcher import match_batch

    cfg = load_settings()
    chosen_model = model or cfg.resolver.model
    batch_data = load_batch(data, batch)
    if batch_data.info.heldout:
        typer.secho(f"Batch {batch} is held out; pilot on a development batch.", err=True)
        raise typer.Exit(code=2)
    found = match_batch(batch_data, cfg.matcher, load_state_codes())
    chosen = pick_pilot(batch_data, found, cfg.resolver.pilot_invoices)
    unresolved = {i.invoice_id for i in arm_invoices(batch_data, found, "rules_llm")}
    hard = [i for i in chosen if i.invoice_id in unresolved]
    easy = [i for i in chosen if i.invoice_id not in unresolved]
    guess = [
        rough_estimate(batch_data, found, cfg, "rules_llm", chosen_model, hard),
        rough_estimate(batch_data, found, cfg, "llm_only", chosen_model, easy),
    ]
    typer.echo(f"Model {chosen_model}; pilot of {len(chosen)} invoices from batch {batch}.")
    typer.echo(
        f"Guess before spending: {sum(g.input_tokens for g in guess):,} tokens in, "
        f"{sum(g.output_tokens for g in guess):,} out, about ${sum(g.cost_usd for g in guess):.4f}"
    )
    for arm in ("llm_only", "rules_llm"):
        est = rough_estimate(batch_data, found, cfg, arm, chosen_model)
        typer.echo(f"  full {arm} on batch {batch}: {est.invoices} invoices, ~${est.cost_usd:.4f}")
    if not live:
        typer.echo("No API call made. Run with --live once the Owner approves the spend.")
        return
    resolver = _resolver(cfg, data, cache, True, chosen_model)
    outcomes = {}
    for inv in chosen:
        rows = (
            [*found.result_for(inv.invoice_id).row_ids]
            + [c.row_id for c in found.result_for(inv.invoice_id).candidates]
            if inv.invoice_id in unresolved
            else supplier_rows(batch_data, inv)
        )
        try:
            outcome = resolver.resolve(build_scope(batch_data, inv, rows))
        except API_ERRORS as err:
            _api_failed(err)
        outcomes[inv.invoice_id] = outcome
        verdict = outcome.proposal.proposed_status.value if outcome.proposal else outcome.rejected
        typer.echo(f"  {inv.invoice_id}: {verdict}, ${outcome.cost_usd:.5f}")
    hard_cost = per_invoice_cost([outcomes[i.invoice_id] for i in hard])
    easy_cost = per_invoice_cost([outcomes[i.invoice_id] for i in easy])
    total = sum(o.cost_usd for o in outcomes.values())
    calls = sum(o.live_calls for o in outcomes.values())
    typer.echo(f"Measured pilot cost: ${total:.4f} ({calls} API calls)")
    n_all = len(batch_data.register)
    typer.echo(
        f"  projected rules_llm on batch {batch}: ${hard_cost * len(unresolved):.4f}; "
        f"llm_only: ${hard_cost * len(unresolved) + easy_cost * (n_all - len(unresolved)):.4f}"
    )


@app.command("migrate")
def migrate(
    db_url: str | None = typer.Option(None, help="Database URL (default: DATABASE_URL)"),
) -> None:
    """Create or upgrade the database schema to the latest migration."""
    from invoiceguard.db.migrate import upgrade_to_head

    typer.echo(f"Database at {upgrade_to_head(db_url)} is up to date.")


if __name__ == "__main__":
    app()
