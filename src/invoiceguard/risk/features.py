"""Turn one analysed invoice into the numbers the risk model sees.

Three groups: which checks fired, how the invoice compares with its PO and
payment, and how it compares with the supplier's own history. Nothing here
reads the labels.
"""

import math
from decimal import Decimal

from invoiceguard.analysis import Analysis
from invoiceguard.generator.inject import HARD_CODES
from invoiceguard.settings import RiskSettings

# Plain-language name per feature, shown as the "reason" next to a risk score.
FEATURE_LABELS = {
    "n_errors": "number of rule errors",
    "n_warnings": "number of warnings",
    "po_exact": "PO number found in our records",
    "po_price_dev_pct": "unit price difference from the PO (%)",
    "po_qty_ratio": "quantity billed vs quantity ordered",
    "paid": "a bank payment was matched",
    "n_payments": "number of bank payments",
    "price_ratio": "unit price vs this supplier's usual price",
    "price_vs_first_ratio": "unit price vs this supplier's first prices",
    "qty_ratio": "quantity vs this supplier's usual quantity",
    "total_ratio": "invoice total vs this supplier's usual total",
    "prior_invoices": "earlier invoices from this supplier",
    "days_since_previous": "days since this supplier's previous invoice",
    "recent_same_items": "invoices for the same items in the last 14 days",
    "recent_total_gap": "difference in total from a recent similar invoice",
    "log_total": "size of the invoice total",
    "limit_ratio": "invoice total vs the approval limit",
    "round_total": "total is a round number",
    "n_lines": "number of line items",
} | {f"has_{code}": f"finding {code}" for code in HARD_CODES}

FEATURE_NAMES = list(FEATURE_LABELS)
ROUND_STEP = Decimal(5000)


def features(a: Analysis, settings: RiskSettings) -> dict[str, float]:
    total = a.invoice.total or Decimal(0)
    h = a.history
    row = {
        "n_errors": sum(f.severity == "error" for f in a.findings),
        "n_warnings": sum(f.severity == "warn" for f in a.findings),
        "po_exact": a.po.how == "exact",
        "po_price_dev_pct": a.po.max_price_dev_pct,
        "po_qty_ratio": a.po.max_qty_ratio,
        "paid": bool(a.payment.txns),
        "n_payments": len(a.payment.txns),
        "price_ratio": h.price_ratio,
        "price_vs_first_ratio": h.price_vs_first_ratio,
        "qty_ratio": h.qty_ratio,
        "total_ratio": h.total_ratio,
        "prior_invoices": h.prior_invoices,
        "days_since_previous": h.days_since_previous,
        "recent_same_items": h.recent_same_items,
        "recent_total_gap": h.recent_total_gap,
        "log_total": math.log10(float(total) + 1),
        "limit_ratio": float(total) / settings.approval_limit,
        "round_total": total > 0 and total % ROUND_STEP == 0,
        "n_lines": len(a.invoice.lines),
    }
    row.update({f"has_{code}": code in a.codes for code in HARD_CODES})
    return {name: float(row[name]) for name in FEATURE_NAMES}
