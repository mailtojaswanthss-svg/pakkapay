"""Command line: `uv run invoiceguard --help`."""

import json
from pathlib import Path

import typer

from invoiceguard.config import load_settings

app = typer.Typer(help="InvoiceGuard: GST invoice checks before payment.", no_args_is_help=True)


@app.command()
def generate(
    out: Path = typer.Option(Path("data/synthetic/full"), help="Output folder"),
    seed: int | None = typer.Option(None, help="Random seed (default: settings.yaml)"),
    n_invoices: int | None = typer.Option(None, help="Number of clean invoices before injection"),
    render: bool = typer.Option(True, help="Render PDF and image files"),
) -> None:
    """Generate the synthetic dataset."""
    from invoiceguard.generator.dataset import generate_dataset

    seed = seed if seed is not None else load_settings()["generator"]["seed"]
    out.mkdir(parents=True, exist_ok=True)
    summary = generate_dataset(seed, out, n_invoices=n_invoices, render=render)
    typer.echo(json.dumps(summary["counts"], indent=2))
    if summary["rates_unverified"]:
        typer.secho(
            "Note: config/hsn_rates.csv is UNVERIFIED. Verify it before reporting results.",
            fg=typer.colors.YELLOW,
        )


@app.command("load-db")
def load_db(
    data: Path = typer.Option(Path("data/synthetic/full"), help="Generated dataset folder"),
    db_url: str = typer.Option("sqlite:///invoiceguard.db", help="Database URL"),
) -> None:
    """Load a generated dataset into the database."""
    from invoiceguard.db.load import load_dataset
    from invoiceguard.db.session import init_db, make_engine, make_session_factory

    engine = make_engine(db_url)
    init_db(engine)
    with make_session_factory(engine)() as session:
        typer.echo(json.dumps(load_dataset(session, data), indent=2))


if __name__ == "__main__":
    app()
