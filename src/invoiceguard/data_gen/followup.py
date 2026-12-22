"""Made-up news a month later: which suppliers fixed their GST filings.

A real follow-up would load the next GSTR-2B from the GST portal. Here a seeded coin
decides supplier by supplier: those who respond report the missing invoice, correct
the tax or file GSTR-3B; the rest change nothing. A corrected row replaces the old
one (a simplification: GSTR-2B lists the amendment separately). It uses only what the
agent already saw plus the books, never the right answers in `truth/`.
"""

import random
from collections.abc import Mapping
from dataclasses import replace
from datetime import date, timedelta

from invoiceguard.data_gen.files import BatchData
from invoiceguard.domain import (
    DocType,
    Gstr2bRow,
    InvoiceStatus,
    PurchaseInvoice,
    SupplierFiling,
    normalise_invoice_number,
)

RESPONDS = 0.6  # share of suppliers who fix the problem within the month
DAYS_LATER = 31
FILED_DAYS_BEFORE = 5  # filings land a few days before the new check


def _next_period(period: str) -> str:
    year, month = map(int, period.split("-"))
    return f"{year + month // 12}-{month % 12 + 1:02d}"


def _reported(inv: PurchaseInvoice, gstin: str, period: str) -> Gstr2bRow:
    """The row the supplier should have filed all along."""
    return Gstr2bRow(
        row_id=f"r{inv.batch}-{inv.invoice_id}",
        batch=inv.batch,
        return_period=period,
        supplier_gstin=gstin,
        doc_type=DocType.INVOICE,
        invoice_number=inv.invoice_number,
        invoice_date=inv.invoice_date,
        place_of_supply=inv.place_of_supply,
        taxable_paise=inv.taxable_paise,
        cgst_paise=inv.cgst_paise,
        sgst_paise=inv.sgst_paise,
        igst_paise=inv.igst_paise,
    )


def a_month_later(held: BatchData, statuses: Mapping[str, str], *, seed: int) -> BatchData:
    """`held` with a later run date and the filings of the suppliers who responded."""
    as_of = held.info.as_of + timedelta(days=DAYS_LATER)
    period = _next_period(held.info.return_period)
    gstins = {v.vendor_id: v.gstin for v in held.vendors}
    rng = random.Random(f"{seed}-{held.info.batch}")
    responding = {
        gstins[v] for v in sorted({i.vendor_id for i in held.register}) if rng.random() < RESPONDS
    }
    rows = [r.model_copy(update={"batch": held.info.batch}) for r in held.gstr2b]
    for inv in held.register:
        gstin = gstins[inv.vendor_id]
        fixable = statuses[inv.invoice_id] in (InvoiceStatus.NOT_IN_2B, InvoiceStatus.TAX_MISMATCH)
        if gstin not in responding or not fixable:
            continue
        number = normalise_invoice_number(inv.invoice_number)
        rows = [
            r
            for r in rows
            if not (
                r.supplier_gstin == gstin
                and r.doc_type is DocType.INVOICE
                and normalise_invoice_number(r.invoice_number) == number
            )
        ]
        rows.append(_reported(inv, gstin, period))
    filed_on = as_of - timedelta(days=FILED_DAYS_BEFORE)
    return replace(
        held,
        info=held.info.model_copy(update={"as_of": as_of, "return_period": period}),
        gstr2b=rows,
        filings=[_filing(f, held.info.batch, responding, filed_on) for f in held.filings],
    )


def _filing(f: SupplierFiling, batch: int, responding: set[str], filed_on: date) -> SupplierFiling:
    update: dict[str, object] = {"batch": batch}
    if f.supplier_gstin in responding and not f.gstr3b_filed_by(filed_on):
        update["gstr3b_filed_on"] = filed_on
    return f.model_copy(update=update)
