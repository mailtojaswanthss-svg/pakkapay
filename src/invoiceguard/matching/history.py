"""Compare an invoice with what the same supplier has billed before.

Invoices must be given in arrival order: each one is compared with the earlier
ones only, then remembered. This is where two findings come from (a repeated
invoice under a new number, and a unit price far above the usual one) and
where the risk model gets its "is this normal for this supplier?" numbers.
"""

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal
from statistics import median

from invoiceguard.rules.types import Finding, RuleInvoice
from invoiceguard.settings import MatchingSettings

TRAILING = 8  # "usual" price and quantity = median of the last 8 times this item was billed
RECENT_DAYS = 14  # how far back "a similar invoice recently" looks

Signature = tuple[tuple[str, str, str], ...]  # sorted (hsn, quantity, unit price) per line


@dataclass
class Past:
    id: str
    number: str
    date: dt.date
    total: Decimal
    signature: Signature
    items: frozenset[str]


@dataclass
class HistoryView:
    """What history says about one invoice (all ratios are 1.0 when there is no history)."""

    prior_invoices: int = 0
    days_since_previous: float = -1.0  # -1 = first invoice from this supplier
    price_ratio: float = 1.0  # worst unit price / usual price
    price_vs_first_ratio: float = 1.0  # worst unit price / the supplier's first prices
    qty_ratio: float = 1.0  # worst quantity / usual quantity
    total_ratio: float = 1.0  # total / the supplier's usual total
    recent_same_items: int = 0  # invoices with the same items in the last 14 days
    recent_total_gap: float = 1.0  # smallest relative gap in total to one of those
    findings: list[Finding] = field(default_factory=list)


def _signature(inv: RuleInvoice) -> Signature:
    return tuple(
        sorted((line.hsn_sac or "", str(line.quantity), str(line.unit_price)) for line in inv.lines)
    )


class History:
    def __init__(self, settings: MatchingSettings, duplicate_window_days: int) -> None:
        self.settings = settings
        self.window = duplicate_window_days
        self.prices: dict[tuple[str, str], list[Decimal]] = {}  # (supplier, hsn) → unit prices
        self.quantities: dict[tuple[str, str], list[Decimal]] = {}
        self.invoices: dict[str, list[Past]] = {}  # supplier → earlier invoices

    def observe(self, inv: RuleInvoice, supplier_id: str | None) -> HistoryView:
        """Compare with earlier invoices from this supplier, then remember this one."""
        view = HistoryView()
        if supplier_id is None or inv.date is None:
            return view
        past = self.invoices.setdefault(supplier_id, [])
        view.prior_invoices = len(past)
        if past:
            view.days_since_previous = float((inv.date - past[-1].date).days)
            if inv.total is not None:
                usual_total = median(p.total for p in past[-TRAILING:])
                view.total_ratio = float(inv.total / usual_total) if usual_total else 1.0
        self._compare_lines(inv, supplier_id, view)
        self._compare_recent(inv, past, view)
        past.append(
            Past(
                id=inv.id,
                number=inv.number or "",
                date=inv.date,
                total=inv.total or Decimal(0),
                signature=_signature(inv),
                items=frozenset(line.hsn_sac or "" for line in inv.lines),
            )
        )
        return view

    def _compare_lines(self, inv: RuleInvoice, supplier_id: str, view: HistoryView) -> None:
        for i, line in enumerate(inv.lines, start=1):
            if not line.hsn_sac:
                continue
            key = (supplier_id, line.hsn_sac)
            prices = self.prices.setdefault(key, [])
            quantities = self.quantities.setdefault(key, [])
            enough = len(prices) >= self.settings.price_history_min
            anomalous = False
            if line.unit_price is not None and enough:
                usual = median(prices[-TRAILING:])
                first = median(prices[: self.settings.price_history_min])
                ratio = float(line.unit_price / usual) if usual else 1.0
                view.price_ratio = max(view.price_ratio, ratio)
                if first:
                    view.price_vs_first_ratio = max(
                        view.price_vs_first_ratio, float(line.unit_price / first)
                    )
                if ratio >= self.settings.price_anomaly_ratio:
                    anomalous = True
                    view.findings.append(
                        Finding(
                            code="PRICE_ANOMALY",
                            severity="warn",
                            message=(
                                f"Line {i}: unit price {line.unit_price} is {ratio:.1f}x this "
                                f"supplier's usual price ({usual}) for HSN/SAC {line.hsn_sac}"
                            ),
                            evidence={
                                "line": str(i),
                                "hsn_sac": line.hsn_sac,
                                "unit_price": str(line.unit_price),
                                "usual_price": str(usual),
                                "ratio": f"{ratio:.2f}",
                            },
                            source="matcher",
                        )
                    )
            if line.quantity is not None and len(quantities) >= self.settings.price_history_min:
                usual_qty = median(quantities[-TRAILING:])
                if usual_qty:
                    view.qty_ratio = max(view.qty_ratio, float(line.quantity / usual_qty))
            # A flagged price isn't remembered, so one bad invoice can't become "usual".
            if line.unit_price is not None and not anomalous:
                prices.append(line.unit_price)
            if line.quantity is not None:
                quantities.append(line.quantity)

    def _compare_recent(self, inv: RuleInvoice, past: list[Past], view: HistoryView) -> None:
        assert inv.date is not None
        items = frozenset(line.hsn_sac or "" for line in inv.lines)
        signature = _signature(inv)
        for old in reversed(past):
            days = (inv.date - old.date).days
            if days > RECENT_DAYS:
                break
            if old.items != items:
                continue
            view.recent_same_items += 1
            if inv.total:
                gap = float(abs(inv.total - old.total) / inv.total)
                view.recent_total_gap = min(view.recent_total_gap, gap)
            repeated = old.signature == signature and old.total == inv.total
            if repeated and days <= self.window and old.number != (inv.number or ""):
                if any(f.code == "DUPLICATE" for f in view.findings):
                    continue
                view.findings.append(
                    Finding(
                        code="DUPLICATE",
                        severity="warn",
                        message=(
                            f"Same items, quantities, prices and total as invoice {old.number} "
                            f"({old.id}) from {days} day(s) earlier, under a new number"
                        ),
                        evidence={"first": old.id, "first_number": old.number, "days": str(days)},
                        source="matcher",
                    )
                )
