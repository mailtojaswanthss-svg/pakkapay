"""Read the GSTR-2B JSON file a business downloads from the GST portal.

GSTN publishes no open schema. The names used here come from two public sources: the
example reply in Vayana's API documentation, and the open-source India Compliance app.
This has not been tried on a real downloaded file. So anything unexpected stops the
import with a reason; it is never skipped in silence.

Two things GSTR-2B does not say, which `answers.py` asks a person for:
- whether the supplier filed GSTR-3B (`supfildt` is its GSTR-1 date);
- which invoice a credit note reduces.
"""

import json
from collections.abc import Collection, Iterator
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, NoReturn

from invoiceguard.books import values
from invoiceguard.domain import Paise, normalise_invoice_number

MAX_BYTES = 100 * 1024 * 1024
MAX_WRAPPERS = 4
TAX_FIELDS = ("txval", "cgst", "sgst", "igst", "cess")
INVOICES = {"b2b": False, "b2ba": True}  # section -> amended?
NOTES = {"cdnr": False, "cdnra": True}

Key = tuple[str, str]  # (supplier GSTIN, normalised document number)


class BadFile(ValueError):
    """The file can't be used. The message says what to do about it."""


@dataclass(frozen=True)
class Document:
    supplier_gstin: str
    supplier_name: str
    is_credit_note: bool
    number: str
    dated: date
    place_of_supply: str
    taxable: Paise
    cgst: Paise
    sgst: Paise
    igst: Paise
    needs_person: str = ""  # why the rules must not settle the invoice this belongs to
    replaces: str = ""  # an amended document's old number

    @property
    def key(self) -> Key:
        return self.supplier_gstin, normalise_invoice_number(self.number)


@dataclass
class Gstr2b:
    buyer_gstin: str
    period: str  # "YYYY-MM"
    documents: list[Document] = field(default_factory=list)
    gstr1_filed: dict[str, date] = field(default_factory=dict)
    not_read: dict[str, int] = field(default_factory=dict)  # section -> entries


def _no_constant(name: str) -> NoReturn:
    raise ValueError(f"{name} is not an amount")


def _load(path: Path) -> Any:
    if path.stat().st_size > MAX_BYTES:
        raise BadFile(f"{path.name} is larger than 100 MB")
    try:
        text = path.read_text(encoding="utf-8-sig")
        return json.loads(text, parse_float=Decimal, parse_constant=_no_constant)
    except (UnicodeDecodeError, ValueError, RecursionError) as err:
        raise BadFile(
            f"{path.name} is not a readable JSON file. Download the GSTR-2B as JSON, not Excel, "
            "and unzip it first"
        ) from err


def _body(path: Path) -> dict[str, Any]:
    """The part holding `docdata`, inside however many `data` wrappers."""
    found = _load(path)
    for _ in range(MAX_WRAPPERS):
        if not isinstance(found, dict):
            break
        if isinstance(found.get("docdata"), dict):
            return found
        found = found.get("data")
    raise BadFile(f"{path.name} has no GSTR-2B documents in it. Is it a GSTR-1 or GSTR-2A file?")


def _list(owner: dict[str, Any], name: str, where: str) -> list[dict[str, Any]]:
    found = owner.get(name)
    if not isinstance(found, list) or not all(isinstance(x, dict) for x in found):
        raise BadFile(f"{where}: {name!r} is not a list of entries")
    return found


def _amounts(doc: dict[str, Any], where: str) -> dict[str, Paise]:
    """Totals on the document itself, or added up from its rate-wise items."""
    parts = [doc] if "txval" in doc else _list(doc, "items", where)
    if not parts or any("txval" not in p for p in parts):
        raise BadFile(f"{where}: no taxable value")
    return {name: sum(values.paise(p.get(name)) for p in parts) for name in TAX_FIELDS}


def _why_person(doc: dict[str, Any], cess: Paise, amended: bool) -> str:
    if amended:
        return "the supplier amended this document"
    if str(doc.get("rev", "N")).upper() != "N":
        return "reverse charge: you pay this GST to the government, not to the supplier"
    if str(doc.get("itcavl", "Y")).upper() != "Y":
        return "GSTR-2B says the credit is not available"
    return "it carries cess, which is not checked here" if cess else ""


def _documents(
    docdata: dict[str, Any], section: str, states: Collection[str], filed: dict[str, date]
) -> Iterator[Document]:
    notes = section in NOTES
    amended = NOTES[section] if notes else INVOICES[section]
    for supplier in _list(docdata, section, section):
        gstin = str(supplier.get("ctin") or "").strip().upper()
        if not gstin:
            raise BadFile(f"{section}: a supplier has no GSTIN")
        if supplier.get("supfildt"):
            filed[gstin] = values.day(supplier["supfildt"])
        for doc in _list(supplier, "nt" if notes else "inv", f"{section} {gstin}"):
            number = values.document_number(doc.get("ntnum" if notes else "inum"))
            where = f"{section} {gstin} {number}"
            try:
                kind = str(doc.get("typ") or "").upper()
                if notes and kind not in ("C", "D"):
                    raise ValueError(f"note type {kind!r} is neither C nor D")
                sums = _amounts(doc, where)
                yield Document(
                    supplier_gstin=gstin,
                    supplier_name=str(supplier.get("trdnm") or "").strip(),
                    is_credit_note=notes and kind == "C",
                    number=number,
                    dated=values.day(doc.get("dt")),
                    place_of_supply=values.state(doc.get("pos"), states, default=values.NOT_GIVEN),
                    taxable=sums["txval"],
                    cgst=sums["cgst"],
                    sgst=sums["sgst"],
                    igst=sums["igst"],
                    needs_person=_why_person(doc, sums["cess"], amended),
                    replaces=str(doc.get("ontnum" if notes else "oinum") or ""),
                )
            except BadFile:
                raise
            except ValueError as err:
                raise BadFile(f"{where}: {err}") from err


def read(paths: Collection[Path], states: Collection[str]) -> Gstr2b:
    """One month's GSTR-2B. Give every part when the portal split a large one."""
    result: Gstr2b | None = None
    for path in paths:
        body = _body(path)
        try:
            gstin = str(body.get("gstin") or "").strip().upper()
            period = values.month(body.get("rtnprd"))
            if not gstin:
                raise ValueError("it does not say whose GSTR-2B it is")
            if result is None:
                result = Gstr2b(gstin, period)
            elif (result.buyer_gstin, result.period) != (gstin, period):
                raise ValueError("it is for a different business or month than the first file")
            docdata: dict[str, Any] = body["docdata"]
            for section, content in docdata.items():
                if section in INVOICES or section in NOTES:
                    result.documents += _documents(docdata, section, states, result.gstr1_filed)
                elif content:
                    size = len(content) if isinstance(content, list | dict) else 1
                    result.not_read[section] = result.not_read.get(section, 0) + size
        except ValueError as err:
            raise BadFile(f"{path.name}: {err}") from err
    if result is None:
        raise BadFile("no GSTR-2B file was given")
    return result
