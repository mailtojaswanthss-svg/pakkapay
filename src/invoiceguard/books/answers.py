"""Ask a person for what GSTR-2B does not say, and read the answers back.

Two small spreadsheets in `<books>/answers/`:
- `suppliers.csv`: when did each supplier file GSTR-3B? (the GST portal's taxpayer
  search shows it). Without it the credit can't be called safe.
- `credit_notes.csv`: which invoice does each credit note reduce?

An empty answer stops the import. It never becomes "filed" or "no credit note".
"""

import csv
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from invoiceguard.books import tables, values
from invoiceguard.books.gstr2b import BadFile, Document, Key
from invoiceguard.domain import format_rupees, normalise_invoice_number

FOLDER = "answers"
NOT_FILED = "not filed"
NOT_LISTED = "none"  # the credit note reduces an invoice that is not in this purchase list
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
SUPPLIER_HEADER = ("Supplier GSTIN", "Supplier name", "Month", "GSTR-3B filed on")
NOTE_HEADER = ("Supplier GSTIN", "Supplier name", "Note number", "Note date", "Value", "Reduces")

FiledOn = dict[str, date | None]  # None: the person says it is not filed


class NeedsAnswers(Exception):
    """The files in `paths` have blanks for a person to fill in."""

    def __init__(self, paths: list[Path]):
        super().__init__("answers needed")
        self.paths = paths


@dataclass(frozen=True)
class Answers:
    filed_3b: FiledOn
    reduces: dict[Key, str]  # credit note -> normalised invoice number, for the ones listed


def _saved(path: Path, columns: Mapping[str, tuple[str, ...]]) -> list[tuple[int, dict[str, str]]]:
    return tables.rows(path, columns) if path.exists() else []


def safe_cell(text: str) -> str:
    """A supplier's name must not run as a formula when the file is opened in Excel."""
    return f"'{text}" if text.startswith(FORMULA_START) else text


def _write(path: Path, header: tuple[str, ...], lines: Sequence[tuple[str, ...]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:  # the mark makes Excel read UTF-8
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows([safe_cell(cell) for cell in line] for line in lines)


def _filed(text: str, as_of: date) -> date | None:
    if text.lower() == NOT_FILED:
        return None
    filed = values.day(text)
    if filed > as_of:
        raise ValueError(f"{text} is after the check date {as_of:%d-%m-%Y}")
    return filed


def _suppliers(path: Path, names: dict[str, str], period: str, as_of: date) -> FiledOn | None:
    columns = {"gstin": ("suppliergstin",), "month": ("month",), "filed": ("gstr3bfiledon",)}
    saved: dict[tuple[str, str], tuple[int, str]] = {}
    for line, c in _saved(path, columns):
        saved[c["gstin"], c["month"]] = (line, c["filed"])
    done: FiledOn = {}
    for gstin in names:
        line, text = saved.get((gstin, period), (0, ""))
        if text:
            try:
                done[gstin] = _filed(text, as_of)
            except ValueError as err:
                raise BadFile(
                    f"{path.name} line {line}: {err}. Write a date or {NOT_FILED!r}"
                ) from err
    if len(done) == len(names):
        return done
    lines = [(g, name, period, saved.get((g, period), (0, ""))[1]) for g, name in names.items()]
    _write(path, SUPPLIER_HEADER, lines)
    return None


def _notes(path: Path, notes: list[Document], booked: set[Key]) -> dict[Key, str] | None:
    columns = {"gstin": ("suppliergstin",), "number": ("notenumber",), "reduces": ("reduces",)}
    saved = {
        (c["gstin"], normalise_invoice_number(c["number"])): (line, c["reduces"])
        for line, c in _saved(path, columns)
    }
    done: dict[Key, str] = {}
    for note in notes:
        line, text = saved.get(note.key, (0, ""))
        if not text:
            continue
        number = "" if text.lower() == NOT_LISTED else normalise_invoice_number(text)
        if number and (note.supplier_gstin, number) not in booked:
            raise BadFile(
                f"{path.name} line {line}: this supplier has no invoice {text} in your purchase "
                f"list. Correct it, or write {NOT_LISTED!r}"
            )
        done[note.key] = number
    if all(n.key in done for n in notes):
        return {k: v for k, v in done.items() if v}
    lines = [
        (
            n.supplier_gstin,
            n.supplier_name,
            n.number,
            f"{n.dated:%d-%m-%Y}",
            format_rupees(n.taxable + n.cgst + n.sgst + n.igst),
            saved.get(n.key, (0, ""))[1],
        )
        for n in notes
    ]
    _write(path, NOTE_HEADER, lines)
    return None


def collect(
    root: Path,
    *,
    suppliers: dict[str, str],
    notes: list[Document],
    booked: set[Key],
    period: str,
    as_of: date,
) -> Answers:
    """Every answer, or `NeedsAnswers` with the files that still have blanks."""
    supplier_file = root / FOLDER / "suppliers.csv"
    note_file = root / FOLDER / "credit_notes.csv"
    filed = _suppliers(supplier_file, suppliers, period, as_of)
    reduces = _notes(note_file, notes, booked)
    blanks = [p for p, a in ((supplier_file, filed), (note_file, reduces)) if a is None]
    if filed is None or reduces is None:
        raise NeedsAnswers(blanks)
    return Answers(filed, reduces)
