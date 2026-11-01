"""The in-memory synthetic corpus that the generator steps build up and modify."""

from dataclasses import dataclass, field
from datetime import date

from pydantic import BaseModel

from invoiceguard.domain import BankTxn, Invoice, Party, PurchaseOrder, Supplier


class InjectedError(BaseModel):
    code: str
    kind: str  # hard: rules can catch it | soft: only statistics can
    variant: str


@dataclass
class Corpus:
    suppliers: dict[str, Supplier]
    buyers: list[Party]
    invoices: dict[str, Invoice]
    pos: dict[str, PurchaseOrder]
    po_of_invoice: dict[str, str]  # ground truth: invoice id → PO id
    end_date: date
    labels: dict[str, list[InjectedError]] = field(default_factory=dict)
    txns: dict[str, BankTxn] = field(default_factory=dict)
    payments: dict[str, list[str]] = field(default_factory=dict)  # invoice id → txn ids
    _next_invoice: int = 0

    def __post_init__(self) -> None:
        self._next_invoice = len(self.invoices)

    def new_invoice_id(self) -> str:
        self._next_invoice += 1
        return f"INV{self._next_invoice:06d}"

    def add_invoice(self, invoice: Invoice, po_id: str) -> None:
        self.invoices[invoice.id] = invoice
        self.po_of_invoice[invoice.id] = po_id

    def label(self, invoice_id: str, code: str, kind: str, variant: str) -> None:
        self.labels.setdefault(invoice_id, []).append(
            InjectedError(code=code, kind=kind, variant=variant)
        )

    def po_for(self, invoice_id: str) -> PurchaseOrder:
        return self.pos[self.po_of_invoice[invoice_id]]
