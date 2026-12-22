"""Read-only supporting records for the web app: who the suppliers are, what they
filed, and an invoice's purchase-register line next to its GSTR-2B rows.

This reads the same files the agent reads (`load_batch`, never `truth/`). It decides
nothing: the approval covers the queued review document, and these records only
help a person judge it. Callers must check that the batch was queued first, so the
held-out batch is not read before its one final run.
"""

import csv
import json
from collections.abc import Iterable
from datetime import date
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from invoiceguard.data_gen.files import BatchData, batch_dir, load_batch
from invoiceguard.db.events import EventType
from invoiceguard.db.models import AuditEvent, QueueItem
from invoiceguard.domain import (
    Gstr2bRow,
    PriorPayout,
    PurchaseInvoice,
    SupplierFiling,
    normalise_invoice_number,
    rupees,
)

LEFT_OUT_FILE = "left_out.csv"
LEFT_OUT_COLUMNS = ("Line", "Supplier", "GSTIN", "Invoice", "Total", "Why a person must look")

RowRole = Literal["matched", "chosen_by_ai", "considered"]


class SupplierOut(BaseModel):
    vendor_id: str
    name: str
    gstin: str
    gstr1_filed_on: date | None  # None: not filed as far as the run date shows
    gstr3b_filed_on: date | None
    filing_known: bool = True  # False: nobody has said, so never call it "not filed"


class LeftOutOut(BaseModel):
    """An invoice of the business's own that was set aside before any rule looked at it."""

    supplier: str
    invoice_number: str
    total_paise: int
    reason: str


class ContextOut(BaseModel):
    buyer: str
    return_period: str
    as_of: date
    suppliers: list[SupplierOut]
    left_out: list[LeftOutOut] = []
    own_books: bool = False  # a business's real records, not the made-up ones


class RowOut(BaseModel):
    role: RowRole
    row: Gstr2bRow


class EvidenceOut(BaseModel):
    invoice: PurchaseInvoice
    rows: list[RowOut]
    filing: SupplierFiling | None
    prior_payouts: list[PriorPayout]


class RecordsUnavailable(LookupError):
    """The source files are missing, or are not the ones this decision was made from."""


def load_records(root: Path, batch: int) -> BatchData:
    try:
        return load_batch(root, batch)
    except FileNotFoundError as err:
        raise RecordsUnavailable(f"the source files for batch {batch} are not here") from err


def left_out(root: Path, batch: int) -> list[LeftOutOut]:
    path = batch_dir(root, batch) / LEFT_OUT_FILE
    if not path.exists():  # the made-up batches have none
        return []
    with path.open(encoding="utf-8-sig", newline="") as f:
        return [
            LeftOutOut(
                supplier=r["Supplier"],
                invoice_number=r["Invoice"],
                total_paise=rupees(r["Total"]),
                reason=r["Why a person must look"],
            )
            for r in csv.DictReader(f)
        ]


def context(
    data: BatchData, own_books: bool = False, left_out: Iterable[LeftOutOut] = ()
) -> ContextOut:
    filings = {f.supplier_gstin: f for f in data.filings}
    as_of = data.info.as_of

    def known(day: date | None) -> date | None:
        return day if day is not None and day <= as_of else None

    return ContextOut(
        buyer=data.buyer.name,
        return_period=data.info.return_period,
        as_of=as_of,
        own_books=own_books,
        left_out=list(left_out),
        suppliers=[
            SupplierOut(
                vendor_id=v.vendor_id,
                name=v.name,
                gstin=v.gstin,
                gstr1_filed_on=known(f.gstr1_filed_on) if f else None,
                gstr3b_filed_on=known(f.gstr3b_filed_on) if f else None,
                filing_known=f is not None,
            )
            for v in data.vendors
            for f in [filings.get(v.gstin)]
        ],
    )


def row_roles(history: Iterable[AuditEvent]) -> dict[str, RowRole]:
    """Which 2B rows the audit log says were used or considered, latest run only."""
    roles: dict[str, RowRole] = {}
    proposed: list[str] = []
    for e in history:
        if e.action == EventType.MATCHED:  # a re-run starts the story again
            roles = dict.fromkeys(e.outputs["candidate_row_ids"], "considered")
            roles |= dict.fromkeys(e.outputs["row_ids"], "matched")
            proposed = []
        elif e.action == EventType.RESOLVER_PROPOSED:
            proposed = _proposed_rows(e.outputs)
        elif e.action == EventType.VERIFIED and e.outputs["passed"]:
            roles |= dict.fromkeys(proposed, "chosen_by_ai")
    return roles


def _proposed_rows(outputs: dict[str, Any]) -> list[str]:
    if outputs.get("rejected"):
        return []
    try:
        rows = json.loads(outputs["raw_output"]).get("matched_row_ids", [])
    except (ValueError, AttributeError):  # model text: may be anything
        return []
    return [r for r in rows if isinstance(r, str)] if isinstance(rows, list) else []


def evidence(data: BatchData, item: QueueItem, history: Iterable[AuditEvent]) -> EvidenceOut:
    inv = next((i for i in data.register if i.invoice_id == item.invoice_id), None)
    shown = item.document
    if inv is None or (inv.invoice_number, inv.total_paise, inv.tax_paise) != (
        shown["invoice_number"],
        shown["total_paise"],
        shown["tax_paise"],
    ):
        raise RecordsUnavailable("the source files changed since this was decided")
    rows = {r.row_id: r for r in data.gstr2b}
    vendor_gstin = next((v.gstin for v in data.vendors if v.vendor_id == inv.vendor_id), None)
    number = normalise_invoice_number(inv.invoice_number)
    as_of = data.info.as_of
    filing = next((f for f in data.filings if f.supplier_gstin == vendor_gstin), None)
    if filing is not None and not filing.gstr3b_filed_by(as_of):
        filing = filing.model_copy(update={"gstr3b_filed_on": None})
    return EvidenceOut(
        invoice=inv,
        rows=[
            RowOut(role=role, row=rows[row_id])
            for row_id, role in row_roles(history).items()
            if row_id in rows
        ],
        filing=filing,
        prior_payouts=[
            p
            for p in data.prior_payouts
            if p.vendor_id == inv.vendor_id and normalise_invoice_number(p.invoice_number) == number
        ],
    )
