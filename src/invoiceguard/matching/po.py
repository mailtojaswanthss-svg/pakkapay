"""Match an invoice to a purchase order and compare the two line by line.

Step 1: the PO number printed on the invoice is looked up exactly.
Step 2: if that number doesn't exist, the supplier's POs are ranked by how well
        their items agree with the invoice, and the best one is *suggested*.
        The invoice is still flagged, because it quotes a PO we don't have.
"""

from dataclasses import dataclass, field
from decimal import Decimal

from rapidfuzz import fuzz

from invoiceguard.domain import POLine, PurchaseOrder
from invoiceguard.matching.data import MatchData
from invoiceguard.rules.types import Finding, RuleInvoice, RuleLine
from invoiceguard.settings import MatchingSettings

DESCRIPTION_MATCH_MIN = 85  # rapidfuzz score (0-100) to treat two descriptions as the same item
SUGGEST_MIN_SCORE = 0.5  # below this, no PO is suggested at all


@dataclass
class POMatch:
    po: PurchaseOrder | None = None
    how: str = "none"  # exact | suggested | none
    score: float = 0.0  # share of invoice lines that agree with the PO
    max_price_dev_pct: float = 0.0  # worst unit-price difference vs the PO (risk feature)
    max_qty_ratio: float = 0.0  # worst invoice quantity / PO quantity (risk feature)
    findings: list[Finding] = field(default_factory=list)


def _po_line_for(line: RuleLine, po: PurchaseOrder) -> POLine | None:
    """The PO line for the same item: by HSN/SAC, else by a similar description."""
    same_code = [p for p in po.lines if line.hsn_sac and p.hsn_sac == line.hsn_sac]
    if len(same_code) == 1:
        return same_code[0]
    pool = same_code or po.lines
    description = line.description
    if not description:
        return same_code[0] if same_code else None
    best = max(pool, key=lambda p: fuzz.token_sort_ratio(p.description, description))
    similar = fuzz.token_sort_ratio(best.description, description) >= DESCRIPTION_MATCH_MIN
    return best if same_code or similar else None


def _pct_diff(value: Decimal, base: Decimal) -> float:
    return float(abs(value - base) / base * 100) if base else 0.0


def compare_lines(
    inv: RuleInvoice, po: PurchaseOrder, settings: MatchingSettings
) -> tuple[dict[str, str], float, float, float]:
    """Problems per line, plus (share of lines that agree, worst price %, worst qty ratio)."""
    problems: dict[str, str] = {}
    worst_price, worst_qty, agree = 0.0, 0.0, 0
    for i, line in enumerate(inv.lines, start=1):
        po_line = _po_line_for(line, po)
        if po_line is None:
            problems[f"line {i}"] = "item is not on the PO"
            continue
        ok = True
        if line.unit_price is not None:
            dev = _pct_diff(line.unit_price, po_line.unit_price)
            worst_price = max(worst_price, dev)
            if dev > settings.po_price_tolerance_pct:
                problems[f"line {i} price"] = (
                    f"unit price {line.unit_price}, PO says {po_line.unit_price} ({dev:.1f}% off)"
                )
                ok = False
        if line.quantity is not None and po_line.quantity:
            ratio = float(line.quantity / po_line.quantity)
            worst_qty = max(worst_qty, ratio)
            if ratio > 1 + settings.po_quantity_tolerance_pct / 100:
                problems[f"line {i} quantity"] = (
                    f"quantity {line.quantity}, PO ordered {po_line.quantity}"
                )
                ok = False
        agree += ok
    share = agree / len(inv.lines) if inv.lines else 0.0
    return problems, share, worst_price, worst_qty


def _suggest(
    inv: RuleInvoice, supplier_id: str | None, data: MatchData, settings: MatchingSettings
) -> tuple[PurchaseOrder | None, float]:
    """The supplier's PO whose items agree best with the invoice (ties: closest date)."""
    best: tuple[float, int, PurchaseOrder] | None = None
    for po in data.pos_by_supplier.get(supplier_id or "", []):
        _, share, _, _ = compare_lines(inv, po, settings)
        days_apart = abs((inv.date - po.date).days) if inv.date else 0
        if best is None or (share, -days_apart) > (best[0], -best[1]):
            best = (share, days_apart, po)
    if best is None or best[0] < SUGGEST_MIN_SCORE:
        return None, 0.0
    return best[2], best[0]


def match_po(
    inv: RuleInvoice, supplier_id: str | None, data: MatchData, settings: MatchingSettings
) -> POMatch:
    exact = data.po_by_number.get(inv.po_number or "")
    if exact is None:
        po, score = _suggest(inv, supplier_id, data, settings)
        evidence = {"po_number": inv.po_number or "(none printed)"}
        if po:
            evidence["closest_po"] = po.number
        what = f"PO {inv.po_number} is not in our records" if inv.po_number else "No PO number"
        finding = Finding(
            code="PO_MISMATCH", severity="warn", message=what, evidence=evidence, source="matcher"
        )
        return POMatch(po, "suggested" if po else "none", score, findings=[finding])

    problems, share, worst_price, worst_qty = compare_lines(inv, exact, settings)
    match = POMatch(exact, "exact", share, worst_price, worst_qty)
    if supplier_id and exact.supplier_id != supplier_id:
        problems["supplier"] = f"PO {exact.number} was raised on a different supplier"
    if problems:
        match.findings.append(
            Finding(
                code="PO_MISMATCH",
                severity="warn",
                message=f"Doesn't agree with PO {exact.number}: " + "; ".join(problems.values()),
                evidence={"po_number": exact.number, **problems},
                source="matcher",
            )
        )
    if inv.date and not exact.date <= inv.date <= exact.valid_until:
        match.findings.append(
            Finding(
                code="DATE_SUSPECT",
                severity="warn",
                message=(
                    f"Invoice date {inv.date} is outside PO {exact.number}'s validity "
                    f"({exact.date} to {exact.valid_until})"
                ),
                evidence={
                    "invoice_date": inv.date.isoformat(),
                    "po_date": exact.date.isoformat(),
                    "po_valid_until": exact.valid_until.isoformat(),
                },
                source="matcher",
            )
        )
    return match
