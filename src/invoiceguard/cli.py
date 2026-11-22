"""Command line: `uv run invoiceguard --help`."""

import json
from pathlib import Path

import typer

from invoiceguard.config import load_settings
from invoiceguard.logging_setup import configure_logging

app = typer.Typer(help="InvoiceGuard: GST invoice checks before payment.", no_args_is_help=True)

STATUS_STYLE = {
    "ok": ("OK  ", typer.colors.GREEN),
    "warn": ("WARN", typer.colors.YELLOW),
    "fail": ("FAIL", typer.colors.RED),
}


@app.callback()
def main(verbose: bool = typer.Option(False, "--verbose", "-v", help="Debug logging")) -> None:
    configure_logging(verbose)


@app.command()
def doctor(
    quick: bool = typer.Option(False, help="Skip the slow PaddlePaddle GPU check"),
) -> None:
    """Check that this machine is ready: GPU, CUDA, OCR, Ollama models, config."""
    from invoiceguard.doctor import run_checks

    checks = run_checks(include_gpu_libs=not quick)
    width = max(len(c.name) for c in checks)
    for check in checks:
        label, colour = STATUS_STYLE[check.status]
        typer.secho(f"[{label}] ", fg=colour, nl=False)
        typer.echo(f"{check.name:<{width}}  {check.detail}")
    if any(c.status == "fail" for c in checks):
        raise typer.Exit(code=1)


@app.command()
def generate(
    out: Path = typer.Option(Path("data/synthetic/full"), help="Output folder"),
    seed: int | None = typer.Option(None, help="Random seed (default: settings.yaml)"),
    n_invoices: int | None = typer.Option(None, help="Number of clean invoices before injection"),
    render: bool = typer.Option(True, help="Render PDF and image files"),
) -> None:
    """Generate the synthetic dataset."""
    from invoiceguard.generator.dataset import generate_dataset

    seed = seed if seed is not None else load_settings().generator.seed
    out.mkdir(parents=True, exist_ok=True)
    summary = generate_dataset(seed, out, n_invoices=n_invoices, render=render)
    typer.echo(json.dumps(summary["counts"], indent=2))
    if summary["rates_unverified"]:
        typer.secho(
            "Note: config/hsn_rates.csv is UNVERIFIED. Verify it before reporting results.",
            fg=typer.colors.YELLOW,
        )


@app.command("extract")
def extract_cmd(
    file: Path = typer.Argument(..., exists=True, help="Invoice PDF or image"),
    engine: str | None = typer.Option(
        None, help="pdf_text | paddle | tesseract (default: by file type)"
    ),
    reread: bool = typer.Option(
        False, help="Blind LLM re-read of low-confidence fields (images only)"
    ),
) -> None:
    """Extract one invoice and print the result as JSON."""
    from invoiceguard.extraction.pipeline import PDF_SUFFIXES, extract

    result = extract(file, engine)
    if reread and file.suffix.lower() not in PDF_SUFFIXES:
        from invoiceguard.config import load_state_names
        from invoiceguard.extraction.reread import reread_low_confidence
        from invoiceguard.llm.base import provider_for

        checked = reread_low_confidence(
            file,
            result,
            provider_for(file),
            load_settings().extraction.min_field_confidence,
            load_state_names(),
        )
        result = checked.invoice
        if checked.needs_human:
            typer.secho(
                f"Needs human extraction: {', '.join(checked.disagreements)}",
                fg=typer.colors.YELLOW,
                err=True,
            )
    typer.echo(result.model_dump_json(indent=2))


def _config_note(publish: bool) -> str:
    """Refuse to publish from unverified GST config; otherwise label the numbers."""
    from invoiceguard.config import load_rate_table
    from invoiceguard.guards import require_verified_config, unverified_config_problems

    rates = load_rate_table()
    if publish:
        require_verified_config(rates)
        return "GST config verified."
    problems = unverified_config_problems(rates)
    if not problems:
        return "GST config verified."
    return (
        f"**Development numbers: the GST config has {len(problems)} unverified part(s), "
        "so these results are not for publication** (`invoiceguard doctor` lists them)."
    )


@app.command("eval-extraction")
def eval_extraction(
    data: Path = typer.Option(Path("data/synthetic/full"), help="Generated dataset folder"),
    split: str = typer.Option("val", help="train | val | test | heldout_type"),
    engines: str = typer.Option("pdf_text,paddle,tesseract", help="Comma-separated engines"),
    limit: int | None = typer.Option(None, help="Max invoices per engine"),
    out: Path = typer.Option(Path("docs/results"), help="Where to write the markdown report"),
    publish: bool = typer.Option(False, help="Fail unless the GST config is verified"),
) -> None:
    """Score extraction against ground truth and write docs/results/extraction_<split>.md."""
    from invoiceguard.evaluation.extraction import evaluate, to_markdown

    note = _config_note(publish)
    report = evaluate(data, split, [e.strip() for e in engines.split(",")], limit)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"extraction_{split}.md"
    path.write_text(to_markdown(report, note), encoding="utf-8", newline="\n")
    typer.echo(f"Wrote {path}")


@app.command("eval-rules")
def eval_rules(
    data: Path = typer.Option(Path("data/synthetic/full"), help="Generated dataset folder"),
    split: str = typer.Option("val", help="train | val | test | heldout_type"),
    engines: str = typer.Option(
        "true,pdf_text", help="Comma-separated: true (ground truth) and/or extraction engines"
    ),
    limit: int | None = typer.Option(None, help="Max invoices per engine"),
    out: Path = typer.Option(Path("docs/results"), help="Where to write the markdown report"),
    publish: bool = typer.Option(False, help="Fail unless the GST config is verified"),
) -> None:
    """Score the rules engine and write docs/results/rules_<split>.md."""
    from invoiceguard.evaluation.rules import evaluate_rules, to_markdown

    note = _config_note(publish)
    report = evaluate_rules(data, split, [e.strip() for e in engines.split(",")], limit)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"rules_{split}.md"
    path.write_text(to_markdown(report, note), encoding="utf-8", newline="\n")
    typer.echo(f"Wrote {path}")


@app.command("eval-matching")
def eval_matching(
    data: Path = typer.Option(Path("data/synthetic/full"), help="Generated dataset folder"),
    split: str = typer.Option("val", help="train | val | test | heldout_type"),
    out: Path = typer.Option(Path("docs/results"), help="Where to write the markdown report"),
    publish: bool = typer.Option(False, help="Fail unless the GST config is verified"),
) -> None:
    """Score rules + PO/payment/history matching and write docs/results/matching_<split>.md."""
    from invoiceguard.evaluation.matching import evaluate_matching, to_markdown

    note = _config_note(publish)
    report = evaluate_matching(data, split)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"matching_{split}.md"
    path.write_text(to_markdown(report, note), encoding="utf-8", newline="\n")
    typer.echo(f"Wrote {path}")


@app.command("eval-risk")
def eval_risk(
    data: Path = typer.Option(Path("data/synthetic/full"), help="Generated dataset folder"),
    split: str = typer.Option("val", help="val | test"),
    out: Path = typer.Option(Path("docs/results"), help="Where to write the markdown report"),
    save_model: bool = typer.Option(True, help="Save the trained model to models/"),
    publish: bool = typer.Option(False, help="Fail unless the GST config is verified"),
) -> None:
    """Train the risk model, calibrate it on val, write docs/results/risk_<split>.md."""
    from invoiceguard.evaluation.risk import evaluate_risk, to_markdown

    note = _config_note(publish)
    report = evaluate_risk(data, split, save_model)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"risk_{split}.md"
    path.write_text(to_markdown(report, note), encoding="utf-8", newline="\n")
    typer.echo(f"Wrote {path}")


@app.command("eval-verdict")
def eval_verdict(
    data: Path = typer.Option(Path("data/synthetic/full"), help="Generated dataset folder"),
    split: str = typer.Option("val", help="train | val | test | heldout_type"),
    engine: str = typer.Option("paddle", help="OCR engine for the image invoices"),
    limit: int | None = typer.Option(None, help="Max image invoices"),
    out: Path = typer.Option(Path("docs/results"), help="Where to write the markdown report"),
    publish: bool = typer.Option(False, help="Fail unless the GST config is verified"),
) -> None:
    """Score the misread-vs-real-error verdict and write docs/results/verdict_<split>.md."""
    from invoiceguard.evaluation.verdict import evaluate_verdict, to_csv, to_markdown

    note = _config_note(publish)
    report = evaluate_verdict(data, split, engine, limit)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"verdict_{split}.md"
    path.write_text(to_markdown(report, note), encoding="utf-8", newline="\n")
    rows = out / f"verdict_{split}_findings.csv"
    rows.write_text(to_csv(report), encoding="utf-8", newline="\n")
    typer.echo(f"Wrote {path} and {rows}")


@app.command("migrate")
def migrate(
    db_url: str | None = typer.Option(None, help="Database URL (default: DATABASE_URL)"),
) -> None:
    """Create or upgrade the database schema to the latest migration."""
    from invoiceguard.db.migrate import upgrade_to_head

    typer.echo(f"Database at {upgrade_to_head(db_url)} is up to date.")


@app.command("load-db")
def load_db(
    data: Path = typer.Option(Path("data/synthetic/full"), help="Generated dataset folder"),
    db_url: str | None = typer.Option(None, help="Database URL (default: DATABASE_URL)"),
) -> None:
    """Migrate the database, then load a generated dataset into it."""
    from invoiceguard.db.load import load_dataset
    from invoiceguard.db.migrate import upgrade_to_head
    from invoiceguard.db.session import make_engine, make_session_factory

    url = upgrade_to_head(db_url)
    with make_session_factory(make_engine(url))() as session:
        typer.echo(json.dumps(load_dataset(session, data), indent=2))


if __name__ == "__main__":
    app()
