"""The resolver's read-only tools, limited to one invoice (PLAN.md, Part 4.4).

Two allow-lists, both enforced here in code, not asked for in a prompt:
1. Tools: the model is offered exactly `TOOL_NAMES`. A call to any other name
   is refused and logged. None of the tools writes anything or moves money.
2. Data: each tool answers only from the `Scope` built for the invoice being
   resolved. Asking for another invoice, GSTIN, period or vendor is refused.

Every call, allowed or refused, is appended to `ToolBox.log`.
"""

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from invoiceguard.data_gen.files import BatchData
from invoiceguard.domain import (
    Gstr2bRow,
    PurchaseInvoice,
    Record,
    SupplierFiling,
    Vendor,
    format_rupees,
    normalise_invoice_number,
)

GET_CANDIDATE_ROWS = "get_candidate_rows"
GET_FILING_STATUS = "get_filing_status"
GET_VENDOR = "get_vendor"
TOOL_NAMES = (GET_CANDIDATE_ROWS, GET_FILING_STATUS, GET_VENDOR)


def _schema(props: dict[str, str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {name: {"type": "string", "description": d} for name, d in props.items()},
        "required": list(props),
        "additionalProperties": False,
    }


TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": GET_CANDIDATE_ROWS,
        "description": "The GSTR-2B rows that might belong to this invoice, with their amounts.",
        "strict": True,
        "input_schema": _schema({"invoice_id": "The invoice being resolved"}),
    },
    {
        "name": GET_FILING_STATUS,
        "description": "When a supplier filed GSTR-1 and GSTR-3B for a return period.",
        "strict": True,
        "input_schema": _schema(
            {"gstin": "The supplier's GSTIN", "period": "The return period, YYYY-MM"}
        ),
    },
    {
        "name": GET_VENDOR,
        "description": (
            "The vendor master record, the vendor's other invoices in the books, "
            "and payments already made to the vendor."
        ),
        "strict": True,
        "input_schema": _schema({"vendor_id": "The vendor's id"}),
    },
]


class ToolCall(Record):
    """One logged call. `allowed` is False when the name or the data was refused."""

    name: str
    arguments: dict[str, str]
    allowed: bool
    result: str


@dataclass(frozen=True)
class Scope:
    """Everything the model may see while resolving one invoice."""

    invoice: PurchaseInvoice
    vendor: Vendor
    rows: tuple[Gstr2bRow, ...]
    filings: tuple[SupplierFiling, ...]
    return_period: str
    as_of: str
    other_invoices: tuple[PurchaseInvoice, ...]
    payouts: tuple[dict[str, str], ...]


def build_scope(data: BatchData, invoice: PurchaseInvoice, row_ids: Iterable[str]) -> Scope:
    vendor = next(v for v in data.vendors if v.vendor_id == invoice.vendor_id)
    wanted = list(dict.fromkeys(row_ids))
    by_id = {r.row_id: r for r in data.gstr2b}
    gstins = {invoice.supplier_gstin, vendor.gstin}
    number = normalise_invoice_number(invoice.invoice_number)
    payouts = tuple(
        {
            "payout_id": p.payout_id,
            "invoice_number": p.invoice_number,
            "amount": format_rupees(p.amount_paise),
            "paid_on": p.paid_on.isoformat(),
            "same_number": str(normalise_invoice_number(p.invoice_number) == number).lower(),
        }
        for p in data.prior_payouts
        if p.vendor_id == vendor.vendor_id
    )
    return Scope(
        invoice=invoice,
        vendor=vendor,
        rows=tuple(by_id[r] for r in wanted),
        filings=tuple(f for f in data.filings if f.supplier_gstin in gstins),
        return_period=data.info.return_period,
        as_of=data.info.as_of.isoformat(),
        other_invoices=tuple(
            i
            for i in data.register
            if i.vendor_id == vendor.vendor_id and i.invoice_id != invoice.invoice_id
        ),
        payouts=payouts,
    )


def supplier_rows(data: BatchData, invoice: PurchaseInvoice) -> list[str]:
    """Every 2B row from the invoice's GSTIN or the vendor's (the LLM-only arm's view)."""
    vendor = next(v for v in data.vendors if v.vendor_id == invoice.vendor_id)
    gstins = {invoice.supplier_gstin, vendor.gstin}
    return [r.row_id for r in data.gstr2b if r.supplier_gstin in gstins]


def describe_row(row: Gstr2bRow) -> dict[str, str]:
    out = {
        "row_id": row.row_id,
        "doc_type": row.doc_type.value,
        "supplier_gstin": row.supplier_gstin,
        "invoice_number": row.invoice_number,
        "invoice_date": row.invoice_date.isoformat(),
        "taxable": format_rupees(row.taxable_paise),
        "cgst": format_rupees(row.cgst_paise),
        "sgst": format_rupees(row.sgst_paise),
        "igst": format_rupees(row.igst_paise),
    }
    if row.original_invoice_number:
        out["original_invoice_number"] = row.original_invoice_number
    return out


def describe_invoice(inv: PurchaseInvoice) -> dict[str, str]:
    return {
        "invoice_id": inv.invoice_id,
        "vendor_id": inv.vendor_id,
        "supplier_gstin": inv.supplier_gstin,
        "invoice_number": inv.invoice_number,
        "invoice_date": inv.invoice_date.isoformat(),
        "place_of_supply": inv.place_of_supply,
        "taxable": format_rupees(inv.taxable_paise),
        "cgst": format_rupees(inv.cgst_paise),
        "sgst": format_rupees(inv.sgst_paise),
        "igst": format_rupees(inv.igst_paise),
        "total": format_rupees(inv.total_paise),
    }


def _dumps(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


class Refused(Exception):
    """A call outside the allow-list. Its message goes back to the model."""


@dataclass
class ToolBox:
    scope: Scope
    log: list[ToolCall] = field(default_factory=list)

    def call(self, name: str, arguments: object) -> tuple[str, bool]:
        """Run one tool call. Returns (result text, is_error)."""
        args = {str(k): str(v) for k, v in arguments.items()} if isinstance(arguments, dict) else {}
        handlers: dict[str, Callable[[dict[str, str]], str]] = {
            GET_CANDIDATE_ROWS: self._rows,
            GET_FILING_STATUS: self._filing,
            GET_VENDOR: self._vendor,
        }
        try:
            if name not in handlers:
                raise Refused(f"unknown tool {name!r}; allowed: {', '.join(TOOL_NAMES)}")
            result, allowed = handlers[name](args), True
        except Refused as err:
            result, allowed = f"refused: {err}", False
        self.log.append(ToolCall(name=name, arguments=args, allowed=allowed, result=result))
        return result, not allowed

    def _rows(self, args: dict[str, str]) -> str:
        if args.get("invoice_id") != self.scope.invoice.invoice_id:
            raise Refused("only the invoice being resolved may be read")
        return _dumps([describe_row(r) for r in self.scope.rows])

    def _filing(self, args: dict[str, str]) -> str:
        gstin, period = args.get("gstin", ""), args.get("period", "")
        if period != self.scope.return_period:
            raise Refused(f"only the period {self.scope.return_period} may be read")
        filing = next((f for f in self.scope.filings if f.supplier_gstin == gstin), None)
        if filing is None:
            known = {self.scope.invoice.supplier_gstin, self.scope.vendor.gstin}
            if gstin not in known:
                raise Refused("only this invoice's and this vendor's GSTINs may be read")
            return _dumps({"gstin": gstin, "period": period, "found": "false"})
        return _dumps(
            {
                "gstin": gstin,
                "period": period,
                "found": "true",
                "gstr1_filed_on": filing.gstr1_filed_on.isoformat()
                if filing.gstr1_filed_on
                else "not filed",
                "gstr3b_filed_on": filing.gstr3b_filed_on.isoformat()
                if filing.gstr3b_filed_on
                else "not filed",
                "run_date": self.scope.as_of,
            }
        )

    def _vendor(self, args: dict[str, str]) -> str:
        if args.get("vendor_id") != self.scope.vendor.vendor_id:
            raise Refused("only this invoice's vendor may be read")
        v = self.scope.vendor
        return _dumps(
            {
                "vendor_id": v.vendor_id,
                "name": v.name,
                "gstin": v.gstin,
                "state_code": v.state_code,
                "other_invoices_in_books": [
                    {
                        "invoice_id": i.invoice_id,
                        "invoice_number": i.invoice_number,
                        "invoice_date": i.invoice_date.isoformat(),
                        "total": format_rupees(i.total_paise),
                    }
                    for i in self.scope.other_invoices
                ],
                "payments_already_made": list(self.scope.payouts),
            }
        )
