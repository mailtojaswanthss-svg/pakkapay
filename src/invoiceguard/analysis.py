"""Run every check on an invoice: exact rules, PO match, payment match, history.

`Analyzer.analyze()` must be called in arrival order (date, then id), because
the duplicate rule and the history comparison only look at earlier invoices.
"""

import datetime as dt
import json
from dataclasses import dataclass
from pathlib import Path

from invoiceguard.config import load_settings
from invoiceguard.domain import Invoice
from invoiceguard.matching.data import MatchData
from invoiceguard.matching.history import History, HistoryView
from invoiceguard.matching.payments import PayInvoice, PaymentMatch, reconcile_payments
from invoiceguard.matching.po import POMatch, match_po
from invoiceguard.rules.engine import SEVERITY_ORDER, default_context, run_rules
from invoiceguard.rules.types import Finding, RuleContext, RuleInvoice
from invoiceguard.settings import AppSettings


@dataclass
class Analysis:
    invoice: RuleInvoice
    supplier_id: str | None
    findings: list[Finding]
    po: POMatch
    payment: PaymentMatch
    history: HistoryView

    @property
    def codes(self) -> set[str]:
        """Finding codes that need attention (info-level notes left out)."""
        return {f.code for f in self.findings if f.severity != "info"}


def reconcile(
    invoices: list[RuleInvoice], data: MatchData, settings: AppSettings
) -> dict[str, PaymentMatch]:
    """Bank reconciliation for every invoice we can identify (supplier, number, date, total)."""
    payable = []
    for inv in invoices:
        supplier_id = data.supplier_id_for(inv.supplier_gstin, inv.po_number)
        if supplier_id and inv.number and inv.date and inv.total is not None:
            name = data.suppliers[supplier_id].party.name
            payable.append(PayInvoice(inv.id, inv.number, name, inv.date, inv.total))
    return reconcile_payments(payable, data.txns, settings.matching)


class Analyzer:
    def __init__(
        self,
        data: MatchData,
        ctx: RuleContext,
        settings: AppSettings,
        payments: dict[str, PaymentMatch],
    ) -> None:
        self.data = data
        self.ctx = ctx
        self.settings = settings
        self.payments = payments
        self.history = History(settings.matching, settings.rules.duplicate_window_days)

    def analyze(self, inv: RuleInvoice) -> Analysis:
        supplier_id = self.data.supplier_id_for(inv.supplier_gstin, inv.po_number)
        findings = run_rules(inv, self.ctx)
        po = match_po(inv, supplier_id, self.data, self.settings.matching)
        payment = self.payments.get(inv.id, PaymentMatch())
        history = self.history.observe(inv, supplier_id)
        # An exact duplicate is already an error; don't repeat it as a history warning.
        exact_duplicate = any(f.code == "DUPLICATE" for f in findings)
        extra = po.findings + payment.findings + history.findings
        findings += [f for f in extra if not (exact_duplicate and f.code == "DUPLICATE")]
        findings.sort(key=lambda f: (SEVERITY_ORDER[f.severity], f.code))
        return Analysis(inv, supplier_id, findings, po, payment, history)


def arrival_order(invoices: list[Invoice]) -> list[Invoice]:
    return sorted(invoices, key=lambda inv: (inv.date, inv.id))


def load_invoices(data_dir: Path) -> list[Invoice]:
    raw = json.loads((data_dir / "invoices.json").read_text(encoding="utf-8"))
    return [Invoice.model_validate(i) for i in raw]


def dataset_as_of(data_dir: Path) -> dt.date:
    manifest = json.loads((data_dir / "manifest.json").read_text(encoding="utf-8"))
    return dt.date.fromisoformat(manifest["as_of_date"])


def analyze_dataset(data_dir: Path) -> list[Analysis]:
    """Every invoice in a generated dataset, on its true fields, in arrival order."""
    settings = load_settings()
    data = MatchData.from_dataset(data_dir)
    invoices = [RuleInvoice.from_domain(i) for i in arrival_order(load_invoices(data_dir))]
    analyzer = Analyzer(
        data,
        default_context(dataset_as_of(data_dir)),
        settings,
        reconcile(invoices, data, settings),
    )
    return [analyzer.analyze(inv) for inv in invoices]
