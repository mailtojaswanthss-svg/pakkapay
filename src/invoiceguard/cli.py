"""Command line: `uv run invoiceguard --help`."""

from pathlib import Path

import typer

from invoiceguard.logging_setup import configure_logging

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
) -> None:
    """Score every arm built so far against the right answers and write eval/report.md."""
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
    try:
        scores = run_evaluation(data, chosen, cfg, final=final)
    except HeldOutRefused as err:
        typer.secho(f"Refused: {err}.", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from err
    write_report(scores, run_info(data, chosen, final), out)
    for s in scores:
        typer.echo(f"{s.arm}: status right {s.status_correct}/{s.n}, escalated {s.escalated}")
    typer.echo(f"Wrote {out}")


@app.command("migrate")
def migrate(
    db_url: str | None = typer.Option(None, help="Database URL (default: DATABASE_URL)"),
) -> None:
    """Create or upgrade the database schema to the latest migration."""
    from invoiceguard.db.migrate import upgrade_to_head

    typer.echo(f"Database at {upgrade_to_head(db_url)} is up to date.")


if __name__ == "__main__":
    app()
