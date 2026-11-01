"""Clean purchase orders and invoices, plus the GST arithmetic they share."""

import random
from collections.abc import Callable
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from invoiceguard.config import RateTable
from invoiceguard.domain import (
    RUPEE,
    Invoice,
    LineItem,
    Party,
    POLine,
    PurchaseOrder,
    Supplier,
    money,
)
from invoiceguard.generator.catalog import CATALOG

PRICE_NOISE_SD = 0.03  # normal order-to-order price variation
PO_LEAD_DAYS = (3, 30)  # PO is raised this many days before the invoice
PO_VALIDITY_DAYS = 90
MAX_LINES = 3
NO_YEAR_STYLE = 2  # index of the invoice number style without a financial year


def financial_year(d: date) -> tuple[int, int]:
    """Indian financial year (April-March) as (start, end) years."""
    start = d.year if d.month >= 4 else d.year - 1
    return start, start + 1


def invoice_number(supplier: Supplier, d: date, seq: int) -> str:
    start, end = financial_year(d)
    fy_short = f"{start % 100:02d}-{end % 100:02d}"
    prefix = supplier.invoice_prefix
    styles = (
        f"{prefix}/{fy_short}/{seq:04d}",
        f"INV-{start % 100:02d}{end % 100:02d}-{seq:04d}",
        f"{prefix}{seq:05d}",
        f"{fy_short}/{prefix}/{seq:03d}",
    )
    return styles[supplier.number_style]


def make_line(
    description: str,
    hsn_sac: str,
    quantity: Decimal,
    unit: str,
    unit_price: Decimal,
    tax_rate: Decimal,
) -> LineItem:
    return LineItem(
        description=description,
        hsn_sac=hsn_sac,
        quantity=quantity,
        unit=unit,
        unit_price=unit_price,
        tax_rate=tax_rate,
        amount=money(quantity * unit_price),
    )


def is_intra_state(invoice: Invoice) -> bool:
    place = invoice.place_of_supply or invoice.buyer.state_code
    return invoice.supplier.state_code == place


def finalize_totals(invoice: Invoice) -> None:
    """Recompute round-off and grand total from the subtotal and taxes."""
    gross = invoice.subtotal + invoice.cgst + invoice.sgst + invoice.igst
    invoice.total = gross.quantize(RUPEE, rounding=ROUND_HALF_UP)
    invoice.round_off = money(invoice.total - gross)


def recompute(invoice: Invoice) -> None:
    """Recompute subtotal, taxes and totals from the line amounts.

    Same state → CGST and SGST in equal halves; different states → IGST.
    """
    invoice.subtotal = money(sum((line.amount for line in invoice.lines), Decimal(0)))
    tax = sum((line.amount * line.tax_rate / 100 for line in invoice.lines), Decimal(0))
    if is_intra_state(invoice):
        half = money(tax / 2)
        invoice.cgst, invoice.sgst, invoice.igst = half, half, money(0)
    else:
        invoice.cgst, invoice.sgst, invoice.igst = money(0), money(0), money(tax)
    finalize_totals(invoice)


def po_from_invoice_lines(po: PurchaseOrder, lines: list[LineItem]) -> None:
    """Make the PO agree with the invoice lines (used when the PO itself was
    issued at the unusual price or quantity)."""
    po.lines = [
        POLine(
            description=entry.description,
            hsn_sac=entry.hsn_sac or "",
            quantity=entry.quantity,
            unit=entry.unit,
            unit_price=entry.unit_price,
        )
        for entry in lines
    ]
    po.total = money(sum((entry.quantity * entry.unit_price for entry in po.lines), Decimal(0)))


def _random_dates(rng: random.Random, start: date, end: date, n: int) -> list[date]:
    span = (end - start).days
    return sorted(start + timedelta(days=rng.randint(0, span)) for _ in range(n))


def make_clean_documents(
    rng: random.Random,
    suppliers: list[Supplier],
    late_starts: dict[str, int],
    buyers: list[Party],
    pick_buyer: Callable[[random.Random, list[Party]], Party],
    rates: RateTable,
    n_invoices: int,
    start: date,
    end: date,
) -> tuple[list[Invoice], list[PurchaseOrder], dict[str, str]]:
    """Return clean invoices, their POs, and invoice id → PO id."""
    weights = [rng.uniform(0.5, 2.0) for _ in suppliers]
    counts = [0] * len(suppliers)
    for idx in rng.choices(range(len(suppliers)), weights=weights, k=n_invoices):
        counts[idx] += 1

    invoices: list[Invoice] = []
    pos: list[PurchaseOrder] = []
    po_of_invoice: dict[str, str] = {}
    for supplier, count in zip(suppliers, counts, strict=True):
        first_day = start + timedelta(days=late_starts.get(supplier.id, 0))
        seq_by_fy: dict[tuple[int, int], int] = {}
        running = 0
        for d in _random_dates(rng, first_day, end, count):
            fy = financial_year(d)
            gap = rng.randint(1, 4)  # gaps: invoices to other customers
            seq_by_fy[fy] = seq_by_fy.get(fy, 0) + gap
            running += gap
            # Styles with the year in the number restart each year; the others run on.
            seq = running if supplier.number_style == NO_YEAR_STYLE else seq_by_fy[fy]
            buyer = pick_buyer(rng, buyers)
            lines = []
            for code in rng.sample(
                supplier.items, k=rng.randint(1, min(MAX_LINES, len(supplier.items)))
            ):
                item = CATALOG[code]
                rate = rates.rate_for(code, d)
                if rate is None:
                    raise ValueError(f"no GST rate for {code} on {d}; check config/hsn_rates.csv")
                price = money(
                    supplier.base_prices[code] * Decimal(str(1 + rng.gauss(0, PRICE_NOISE_SD)))
                )
                lines.append(
                    make_line(
                        rng.choice(item.descriptions),
                        code,
                        Decimal(rng.randint(*item.qty_range)),
                        item.unit,
                        price,
                        rate,
                    )
                )

            po_date = d - timedelta(days=rng.randint(*PO_LEAD_DAYS))
            po_id = f"PO{len(pos) + 1:06d}"
            po = PurchaseOrder(
                id=po_id,
                number=f"PO/{financial_year(po_date)[0] % 100:02d}/{len(pos) + 1:05d}",
                supplier_id=supplier.id,
                buyer_gstin=buyer.gstin or "",
                date=po_date,
                valid_until=po_date + timedelta(days=PO_VALIDITY_DAYS),
                lines=[],
                total=money(0),
            )
            po_from_invoice_lines(po, lines)
            pos.append(po)

            invoice = Invoice(
                id=f"INV{len(invoices) + 1:06d}",
                number=invoice_number(supplier, d, seq),
                date=d,
                supplier_id=supplier.id,
                supplier=supplier.party.model_copy(),
                buyer=buyer.model_copy(),
                place_of_supply=buyer.state_code,
                po_number=po.number,
                lines=lines,
                subtotal=money(0),
                cgst=money(0),
                sgst=money(0),
                igst=money(0),
                round_off=money(0),
                total=money(0),
            )
            recompute(invoice)
            invoices.append(invoice)
            po_of_invoice[invoice.id] = po_id
    invoices.sort(key=lambda inv: (inv.date, inv.id))
    return invoices, pos, po_of_invoice
