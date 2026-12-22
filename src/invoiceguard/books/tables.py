"""Read the spreadsheets a business keeps: purchases and past payments, saved as CSV."""

import csv
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from invoiceguard.books import values
from invoiceguard.books.gstr2b import MAX_BYTES, BadFile, Key
from invoiceguard.domain import Paise, normalise_invoice_number, rupees

ROUND_OFF = rupees(1)  # invoices are often rounded to the rupee
PROBLEMS_SHOWN = 15

# What our columns may be called. Compared in lower case with only letters and digits kept.
PURCHASE_COLUMNS: dict[str, tuple[str, ...]] = {
    "gstin": ("suppliergstin", "gstin", "gstinofsupplier", "vendorgstin", "partygstin", "gstinuin"),
    "name": (
        "suppliername",
        "name",
        "vendorname",
        "partyname",
        "supplier",
        "vendor",
        "particulars",
    ),
    "number": ("invoicenumber", "invoiceno", "billno", "billnumber", "supplierinvoiceno"),
    "dated": ("invoicedate", "date", "billdate", "supplierinvoicedate"),
    "taxable": ("taxablevalue", "taxable", "taxableamount"),
    "cgst": ("cgst", "cgstamount", "centraltax"),
    "sgst": ("sgst", "sgstamount", "stateuttax", "sgstutgst", "statetax"),
    "igst": ("igst", "igstamount", "integratedtax"),
    "total": (
        "total",
        "invoicevalue",
        "invoicetotal",
        "totalamount",
        "grosstotal",
        "invoiceamount",
    ),
    "cess": ("cess", "cessamount"),
    "place": ("placeofsupply", "pos"),
    "hsn": ("hsn", "hsncode", "hsnsac"),
}
PURCHASE_OPTIONAL = frozenset({"cess", "place", "hsn"})
PAYMENT_COLUMNS: dict[str, tuple[str, ...]] = {
    "gstin": PURCHASE_COLUMNS["gstin"],
    "number": PURCHASE_COLUMNS["number"],
    "amount": ("amount", "amountpaid", "paid", "paidamount"),
    "paid_on": ("paidon", "date", "paymentdate", "paiddate"),
}


@dataclass(frozen=True)
class Purchase:
    line: int
    gstin: str
    name: str
    number: str
    dated: date
    place: str
    hsn: str
    taxable: Paise
    cgst: Paise
    sgst: Paise
    igst: Paise
    cess: Paise
    rounded_off: bool

    @property
    def key(self) -> Key:
        return self.gstin, normalise_invoice_number(self.number)

    @property
    def total(self) -> Paise:
        return self.taxable + self.cgst + self.sgst + self.igst


@dataclass(frozen=True)
class Payment:
    gstin: str
    number: str
    amount: Paise
    paid_on: date


def _plain(header: str) -> str:
    return "".join(c for c in header.lower() if c.isalnum())


def _text(path: Path) -> str:
    if path.stat().st_size > MAX_BYTES:
        raise BadFile(f"{path.name} is larger than 100 MB")
    raw = path.read_bytes()
    if raw.startswith((b"PK", b"\xd0\xcf")):
        raise BadFile(f"{path.name} is an Excel workbook. In Excel, save it as CSV UTF-8 first")
    for encoding in ("utf-8-sig", "cp1252"):  # Excel's two usual ways to save a CSV
        try:
            text = raw.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\0" not in text:
            return text
    raise BadFile(f"{path.name} is not a CSV file saved as UTF-8")


def rows(
    path: Path, wanted: Mapping[str, tuple[str, ...]], optional: Collection[str] = ()
) -> list[tuple[int, dict[str, str]]]:
    """(line number, our column -> text) for every line that isn't blank."""
    reader = csv.reader(_text(path).splitlines(keepends=True))
    try:
        header = [_plain(h) for h in next(reader, [])]
        columns: dict[str, int] = {}
        for ours, names in wanted.items():
            places = [i for i, h in enumerate(header) if h in names]
            if len(places) > 1:
                raise BadFile(f"{path.name}: more than one column could be the {ours}")
            if places:
                columns[ours] = places[0]
            elif ours not in optional:
                raise BadFile(f"{path.name}: no column for {ours}. Name it {names[0]!r}")
        found = []
        for cells in reader:
            if not any(c.strip() for c in cells):
                continue
            if len(cells) != len(header):
                raise BadFile(
                    f"{path.name} line {reader.line_num}: {len(cells)} cells under "
                    f"{len(header)} headings. Is there a comma outside quotes?"
                )
            found.append((reader.line_num, {k: cells[i].strip() for k, i in columns.items()}))
    except csv.Error as err:
        raise BadFile(f"{path.name}: {err}") from err
    return found


def _read_all[T](
    path: Path,
    lines: Sequence[tuple[int, dict[str, str]]],
    make: Callable[[int, dict[str, str]], T],
) -> list[T]:
    """Every line, or none: one bad line stops the import and all bad lines are listed."""
    done, problems = [], []
    for line, cells in lines:
        try:
            done.append(make(line, cells))
        except ValueError as err:
            problems.append(f"  line {line}: {err}")
    if problems:
        more = len(problems) - PROBLEMS_SHOWN
        tail = [f"  and {more} more"] if more > 0 else []
        raise BadFile("\n".join([f"{path.name}:", *problems[:PROBLEMS_SHOWN], *tail]))
    return done


def purchases(path: Path, states: Collection[str], buyer_state: str) -> list[Purchase]:
    def make(line: int, c: dict[str, str]) -> Purchase:
        money = {k: values.paise(c[k]) for k in ("taxable", "cgst", "sgst", "igst")}
        cess, total = values.paise(c.get("cess")), values.paise(c["total"])
        gap = total - sum(money.values()) - cess
        if abs(gap) > ROUND_OFF:
            raise ValueError("the total is not taxable value + GST")
        if not total:
            raise ValueError("the total is zero")
        return Purchase(
            line=line,
            gstin=c["gstin"].upper().replace(" ", ""),
            name=c["name"] or c["gstin"],
            number=values.document_number(c["number"]),
            dated=values.day(c["dated"]),
            place=values.state(c.get("place"), states, buyer_state),
            hsn=c.get("hsn") or values.NOT_GIVEN,
            cess=cess,
            rounded_off=gap != 0,
            **money,
        )

    found = _read_all(path, rows(path, PURCHASE_COLUMNS, PURCHASE_OPTIONAL), make)
    if not found:
        raise BadFile(f"{path.name} has no invoices in it")
    amounts: dict[Key, tuple[int, Paise]] = {}
    for p in found:
        line, total = amounts.setdefault(p.key, (p.line, p.total))
        if p.gstin and total != p.total:  # the same amount twice is a double booking: rules stop it
            raise BadFile(
                f"{path.name}: lines {line} and {p.line} are both invoice {p.number} with "
                "different amounts. Put each invoice on one line, with its GST rates added up"
            )
    return found


def payments(path: Path) -> list[Payment]:
    def make(line: int, c: dict[str, str]) -> Payment:
        amount = values.paise(c["amount"])
        if not amount:
            raise ValueError("the amount paid is zero")
        return Payment(
            gstin=c["gstin"].upper().replace(" ", ""),
            number=values.document_number(c["number"]),
            amount=amount,
            paid_on=values.day(c["paid_on"]),
        )

    return _read_all(path, rows(path, PAYMENT_COLUMNS), make)
