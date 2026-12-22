"""Turn a business's own files into a batch the unchanged pipeline can check.

What the rules can't judge safely is left out and listed for a person, with the
reason: it is never paid and never dropped in silence.
"""

import csv
import shutil
from collections import Counter
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from invoiceguard.books import answers, gstr2b, tables
from invoiceguard.books.gstr2b import BadFile, Document, Gstr2b, Key
from invoiceguard.books.tables import Purchase
from invoiceguard.config import load_state_codes
from invoiceguard.data_gen.files import (
    BatchData,
    batch_dir,
    read_csv,
    write_batch,
    write_csv,
    write_json,
)
from invoiceguard.domain import (
    BatchInfo,
    Buyer,
    DocType,
    Gstr2bRow,
    PriorPayout,
    PurchaseInvoice,
    SupplierFiling,
    Vendor,
    normalise_invoice_number,
)
from invoiceguard.evaluation.arms import ARM_RULES_ONLY, rules_only
from invoiceguard.followup import FOLLOW_UPS
from invoiceguard.pipeline import BatchRecord, run_batch
from invoiceguard.review_data import LEFT_OUT_COLUMNS, LEFT_OUT_FILE
from invoiceguard.rules.gstin import validate_gstin
from invoiceguard.settings import AppSettings

REGISTER_FILE = "purchase_register.csv"


@dataclass(frozen=True)
class LeftOut:
    purchase: Purchase
    reason: str


@dataclass(frozen=True)
class Prepared:
    data: BatchData
    left_out: list[LeftOut]
    not_read: dict[str, int]  # GSTR-2B sections this can't use
    rounded_off: int
    after_period: int  # purchases dated later than the GSTR-2B month
    ignored_payments: int  # to suppliers not in this purchase list


def _batches(root: Path) -> list[int]:
    return sorted(int(p.name.removeprefix("batch_")) for p in root.glob("batch_[0-9]*"))


def _next_batch(root: Path, heldout: int) -> int:
    """The next free number, passing over the one the project's final test reserves."""
    number = max(_batches(root), default=0) + 1
    number += number == heldout
    if number >= FOLLOW_UPS:
        raise BadFile(f"{root} already holds {FOLLOW_UPS - 1} batches. Use a new folder")
    return number


def _checked_before(root: Path) -> dict[Key, int]:
    """Invoices already in an earlier batch: checking one twice could pay it twice."""
    seen: dict[Key, int] = {}
    for number in _batches(root):
        folder = batch_dir(root, number)
        for i in read_csv(folder / REGISTER_FILE, PurchaseInvoice):
            seen[i.supplier_gstin, normalise_invoice_number(i.invoice_number)] = number
    return seen


def _reasons(books: Gstr2b, reduces: dict[Key, str]) -> dict[Key, str]:
    """Invoices GSTR-2B itself says something unusual about."""
    found: dict[Key, str] = {}
    for d in books.documents:
        if d.is_credit_note:
            if d.key in reduces:
                found[d.supplier_gstin, reduces[d.key]] = f"credit note {d.number} reduces it"
        elif d.needs_person:
            for number in (d.number, d.replaces):
                if number:
                    found[d.supplier_gstin, normalise_invoice_number(number)] = d.needs_person
    return found


def _sort(
    purchases: list[Purchase], before: dict[Key, int], unusual: dict[Key, str]
) -> tuple[list[Purchase], list[LeftOut]]:
    keep, out = [], []
    for p in purchases:
        if not p.gstin:
            reason = "no supplier GSTIN, so there is no GST credit to check"
        elif p.key in before:
            reason = f"already checked in batch {before[p.key]}"
        elif p.key in unusual:
            reason = unusual[p.key]
        elif p.cess:
            reason = "it carries cess, which is not checked here"
        else:
            keep.append(p)
            continue
        out.append(LeftOut(p, reason))
    return keep, out


def _vendors(root: Path, purchases: list[Purchase]) -> dict[str, Vendor]:
    """GSTIN -> supplier. Known suppliers keep their id; new ones are added."""
    path = root / "vendors.csv"
    vendors = {v.gstin: v for v in read_csv(path, Vendor)} if path.exists() else {}
    for p in purchases:
        if p.gstin not in vendors:
            vendors[p.gstin] = Vendor(
                vendor_id=f"S{len(vendors) + 1:04d}",
                name=p.name,
                gstin=p.gstin,
                state_code=p.gstin[:2],
            )
    return vendors


def _row(n: int, batch: int, period: str, d: Document, reduces: str | None) -> Gstr2bRow:
    return Gstr2bRow(
        row_id=f"b{batch}-r{n:04d}",
        batch=batch,
        return_period=period,
        supplier_gstin=d.supplier_gstin,
        doc_type=DocType.CREDIT_NOTE if d.is_credit_note else DocType.INVOICE,
        invoice_number=d.number,
        invoice_date=d.dated,
        original_invoice_number=reduces,
        place_of_supply=d.place_of_supply,
        taxable_paise=d.taxable,
        cgst_paise=d.cgst,
        sgst_paise=d.sgst,
        igst_paise=d.igst,
    )


def _invoice(n: int, batch: int, vendor: Vendor, p: Purchase) -> PurchaseInvoice:
    return PurchaseInvoice(
        invoice_id=f"b{batch}-i{n:04d}",
        batch=batch,
        vendor_id=vendor.vendor_id,
        supplier_gstin=p.gstin,
        invoice_number=p.number,
        invoice_date=p.dated,
        place_of_supply=p.place,
        hsn=p.hsn,
        taxable_paise=p.taxable,
        cgst_paise=p.cgst,
        sgst_paise=p.sgst,
        igst_paise=p.igst,
        total_paise=p.total,
    )


def _buyer(root: Path, name: str, books: Gstr2b, states: Collection[str]) -> Buyer:
    checked = validate_gstin(books.buyer_gstin, states)
    if not checked.valid:
        raise BadFile(f"the GSTR-2B is for {books.buyer_gstin}, not a valid GSTIN")
    path = root / "buyer.json"
    if path.exists():
        saved = Buyer.model_validate_json(path.read_text(encoding="utf-8"))
        if saved.gstin != books.buyer_gstin:
            raise BadFile(
                f"{root} holds the books of {saved.gstin}, but this GSTR-2B is for "
                f"{books.buyer_gstin}. Use a separate folder for each business"
            )
    return Buyer(name=name, gstin=books.buyer_gstin, state_code=books.buyer_gstin[:2])


def prepare(
    root: Path,
    *,
    name: str,
    purchases_file: Path,
    gstr2b_files: list[Path],
    payments_file: Path | None,
    as_of: date,
    heldout_batch: int,
) -> Prepared:
    """Read and check everything. Writes only the question files, never a batch."""
    states = load_state_codes()
    books = gstr2b.read(gstr2b_files, states)
    buyer = _buyer(root, name, books, states)
    if f"{as_of:%Y-%m}" <= books.period:
        raise BadFile(f"GSTR-2B for {books.period} can't be checked on {as_of}, before it is made")
    purchases = tables.purchases(purchases_file, states, buyer.state_code)
    late = [p.line for p in purchases if p.dated > as_of]
    if late:
        raise BadFile(f"{purchases_file.name} line {late[0]}: the date is after {as_of:%d-%m-%Y}")

    in_2b = {d.supplier_gstin for d in books.documents if not d.is_credit_note}
    names = {p.gstin: p.name for p in purchases if p.gstin}
    asked = answers.collect(
        root,
        suppliers={g: n for g, n in names.items() if g in in_2b},
        notes=[d for d in books.documents if d.is_credit_note and d.supplier_gstin in names],
        booked={p.key for p in purchases},
        period=books.period,
        as_of=as_of,
    )
    keep, left_out = _sort(purchases, _checked_before(root), _reasons(books, asked.reduces))
    if not keep:
        why = Counter(x.reason for x in left_out).most_common(1)[0][0]
        raise BadFile(f"no invoice is left to check. The most common reason: {why}")

    batch = _next_batch(root, heldout_batch)
    vendors = _vendors(root, keep)
    paid = tables.payments(payments_file) if payments_file else []
    ours = [p for p in paid if p.gstin in vendors]
    data = BatchData(
        info=BatchInfo(batch=batch, return_period=books.period, as_of=as_of, heldout=False),
        buyer=buyer,
        vendors=list(vendors.values()),
        register=[_invoice(n, batch, vendors[p.gstin], p) for n, p in enumerate(keep, 1)],
        gstr2b=[
            _row(n, batch, books.period, d, asked.reduces.get(d.key) if d.is_credit_note else None)
            for n, d in enumerate(books.documents, 1)
        ],
        filings=[
            SupplierFiling(
                batch=batch,
                supplier_gstin=gstin,
                return_period=books.period,
                gstr1_filed_on=books.gstr1_filed.get(gstin),
                gstr3b_filed_on=filed,
            )
            for gstin, filed in asked.filed_3b.items()
        ],
        prior_payouts=[
            PriorPayout(
                payout_id=f"b{batch}-p{n:04d}",
                batch=batch,
                vendor_id=vendors[p.gstin].vendor_id,
                invoice_number=p.number,
                amount_paise=p.amount,
                paid_on=p.paid_on,
            )
            for n, p in enumerate(ours, 1)
        ],
    )
    return Prepared(
        data=data,
        left_out=left_out,
        not_read=books.not_read,
        rounded_off=sum(p.rounded_off for p in keep),
        after_period=sum(f"{p.dated:%Y-%m}" > books.period for p in keep),
        ignored_payments=len(paid) - len(ours),
    )


def _write_left_out(path: Path, left_out: list[LeftOut]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(LEFT_OUT_COLUMNS)
        for x in left_out:
            p = x.purchase
            cells = (p.name, p.gstin, p.number, f"{(p.total + p.cess) / 100:.2f}", x.reason)
            writer.writerow((p.line, *(answers.safe_cell(c) for c in cells)))


def save_and_check(
    root: Path, ready: Prepared, factory: sessionmaker[Session], cfg: AppSettings
) -> BatchRecord:
    """Write the batch and decide it with plain rules: real books never go to an AI model.

    If the check fails, the new batch's folder goes too, so it can simply be run again.
    """
    folder = batch_dir(root, ready.data.info.batch)
    folder.mkdir(parents=True)  # refuses to write over an existing batch
    try:
        write_json(root / "buyer.json", ready.data.buyer.model_dump(mode="json"))
        write_csv(root / "vendors.csv", Vendor, ready.data.vendors)
        write_batch(root, ready.data)
        _write_left_out(folder / LEFT_OUT_FILE, ready.left_out)
        return run_batch(factory, ready.data, cfg, ARM_RULES_ONLY, rules_only)
    except Exception:
        shutil.rmtree(folder)
        raise
