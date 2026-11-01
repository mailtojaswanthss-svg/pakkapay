"""Load a generated dataset folder into the database."""

import csv
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from invoiceguard.db import models
from invoiceguard.db.audit import append_event
from invoiceguard.domain import BankTxn, Invoice, PurchaseOrder, Supplier


def load_dataset(session: Session, data_dir: Path) -> dict[str, int]:
    def read(name: str) -> Any:
        return json.loads((data_dir / name).read_text(encoding="utf-8"))

    suppliers = [Supplier.model_validate(s) for s in read("suppliers.json")]
    pos = [PurchaseOrder.model_validate(p) for p in read("purchase_orders.json")]
    invoices = [Invoice.model_validate(i) for i in read("invoices.json")]
    labels = {entry["invoice_id"]: entry for entry in read("labels.json")}

    for s in suppliers:
        session.add(
            models.Supplier(
                id=s.id,
                name=s.party.name,
                gstin=s.party.gstin,
                state_code=s.party.state_code,
                typical_items=s.items,
                price_profile={k: str(v) for k, v in s.base_prices.items()},
            )
        )
    session.flush()  # no ORM relationships between these tables, so insert parents first
    for po in pos:
        session.add(
            models.PurchaseOrder(
                id=po.id,
                number=po.number,
                supplier_id=po.supplier_id,
                date=po.date,
                valid_until=po.valid_until,
                items=[entry.model_dump(mode="json") for entry in po.lines],
                total=po.total,
            )
        )
    session.flush()
    for inv in invoices:
        label = labels[inv.id]
        session.add(
            models.Invoice(
                id=inv.id,
                supplier_id=inv.supplier_id,
                number=inv.number,
                date=inv.date,
                supplier_gstin=inv.supplier.gstin,
                buyer_gstin=inv.buyer.gstin,
                place_of_supply=inv.place_of_supply,
                po_number=inv.po_number,
                subtotal=inv.subtotal,
                cgst=inv.cgst,
                sgst=inv.sgst,
                igst=inv.igst,
                round_off=inv.round_off,
                total=inv.total,
                source_file=label["file"],
                status="received",
                line_items=[
                    models.LineItem(
                        description=entry.description,
                        hsn_sac=entry.hsn_sac,
                        quantity=entry.quantity,
                        unit_price=entry.unit_price,
                        tax_rate=entry.tax_rate,
                        amount=entry.amount,
                    )
                    for entry in inv.lines
                ],
            )
        )
    session.flush()
    for inv in invoices:
        session.add(
            models.Label(
                invoice_id=inv.id,
                injected_error_types=[e["code"] for e in labels[inv.id]["errors"]],
                split=labels[inv.id]["split"],
            )
        )
    with (data_dir / "bank_txns.csv").open(encoding="utf-8", newline="") as f:
        txns = [BankTxn.model_validate(row) for row in csv.DictReader(f)]
    for t in txns:
        session.add(
            models.BankTxn(
                id=t.id,
                date=t.date,
                amount=Decimal(t.amount),
                reference=t.reference,
                counterparty=t.counterparty,
            )
        )
    counts = {
        "suppliers": len(suppliers),
        "purchase_orders": len(pos),
        "invoices": len(invoices),
        "bank_txns": len(txns),
    }
    append_event(session, "system", "dataset_loaded", {"data_dir": str(data_dir)}, counts)
    session.commit()
    return counts
