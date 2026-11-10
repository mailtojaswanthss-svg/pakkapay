"""The reference data the matcher looks things up in: suppliers, POs and bank payments."""

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path

from invoiceguard.domain import BankTxn, PurchaseOrder, Supplier
from invoiceguard.generator.bank import COUNTERPARTY_MAX_LEN


def bank_name(supplier_name: str) -> str:
    """How a supplier's name appears on a bank statement (upper case, cut short)."""
    return supplier_name.upper()[:COUNTERPARTY_MAX_LEN]


@dataclass
class MatchData:
    suppliers: dict[str, Supplier]
    pos: list[PurchaseOrder]
    txns: list[BankTxn]
    supplier_by_gstin: dict[str, str] = field(init=False)
    po_by_number: dict[str, PurchaseOrder] = field(init=False)
    pos_by_supplier: dict[str, list[PurchaseOrder]] = field(init=False)

    def __post_init__(self) -> None:
        self.supplier_by_gstin = {
            s.party.gstin: s.id for s in self.suppliers.values() if s.party.gstin
        }
        self.po_by_number = {po.number: po for po in self.pos}
        self.pos_by_supplier = {}
        for po in self.pos:
            self.pos_by_supplier.setdefault(po.supplier_id, []).append(po)

    def supplier_id_for(self, gstin: str | None, po_number: str | None) -> str | None:
        """Who sent this invoice: by GSTIN, or failing that by the PO it quotes."""
        if gstin and gstin in self.supplier_by_gstin:
            return self.supplier_by_gstin[gstin]
        if po_number and po_number in self.po_by_number:
            return self.po_by_number[po_number].supplier_id
        return None

    @classmethod
    def from_dataset(cls, data_dir: Path) -> "MatchData":
        def load(name: str) -> list[dict[str, object]]:
            return json.loads((data_dir / name).read_text(encoding="utf-8"))  # type: ignore[no-any-return]

        suppliers = [Supplier.model_validate(s) for s in load("suppliers.json")]
        pos = [PurchaseOrder.model_validate(p) for p in load("purchase_orders.json")]
        with (data_dir / "bank_txns.csv").open(encoding="utf-8", newline="") as f:
            txns = [BankTxn.model_validate(row) for row in csv.DictReader(f)]
        return cls({s.id: s for s in suppliers}, pos, txns)
