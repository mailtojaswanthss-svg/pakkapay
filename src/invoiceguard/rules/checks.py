"""The week-3 exact rules (PLAN_v1.md, Part E). Pure functions, no DB, no LLM.

The arithmetic here is written again on purpose rather than imported from the
generator, so the generator and the rules can't share a bug.
"""

import datetime as dt
from collections.abc import Callable
from decimal import ROUND_HALF_UP, Decimal

from invoiceguard.domain import money
from invoiceguard.rules.gstin import validate_gstin
from invoiceguard.rules.types import ZERO, Finding, RuleContext, RuleInvoice

Check = Callable[[RuleInvoice, RuleContext], list[Finding]]
PAISA = Decimal("0.01")
FY_START_MONTH = 4  # Indian financial year starts in April


def _tolerance(ctx: RuleContext) -> Decimal:
    return Decimal(str(ctx.settings.amount_tolerance))


def gstin_invalid(inv: RuleInvoice, ctx: RuleContext) -> list[Finding]:
    findings = []
    for party, gstin in (("supplier", inv.supplier_gstin), ("buyer", inv.buyer_gstin)):
        if not gstin:
            continue
        result = validate_gstin(gstin, ctx.state_codes)
        if not result.valid:
            findings.append(
                Finding(
                    code="GSTIN_INVALID",
                    severity="error",
                    message=f"{party} GSTIN {gstin} is invalid: {result.reason}",
                    evidence={"party": party, "gstin": gstin, "reason": result.reason or ""},
                )
            )
    return findings


def _intra_state(inv: RuleInvoice) -> bool | None:
    place = inv.place_of_supply or inv.buyer_state
    if not inv.supplier_state or not place:
        return None
    return inv.supplier_state == place


def tax_split_wrong(inv: RuleInvoice, ctx: RuleContext) -> list[Finding]:
    intra = _intra_state(inv)
    if intra is None or inv.cgst is None or inv.sgst is None or inv.igst is None:
        return []
    if intra:
        ok = inv.igst == ZERO and abs(inv.cgst - inv.sgst) <= PAISA
        expected = "CGST + SGST in equal halves, no IGST"
    else:
        ok = inv.cgst == ZERO and inv.sgst == ZERO
        expected = "IGST only"
    if ok:
        return []
    return [
        Finding(
            code="TAX_SPLIT_WRONG",
            severity="error",
            message=f"{'Intra' if intra else 'Inter'}-state supply should charge {expected}",
            evidence={
                "supplier_state": inv.supplier_state or "",
                "place_of_supply": inv.place_of_supply or inv.buyer_state or "",
                "cgst": str(inv.cgst),
                "sgst": str(inv.sgst),
                "igst": str(inv.igst),
            },
        )
    ]


def tax_rate_mismatch(inv: RuleInvoice, ctx: RuleContext) -> list[Finding]:
    if inv.date is None:
        return []
    findings = []
    for i, line in enumerate(inv.lines, start=1):
        if not line.hsn_sac or line.tax_rate is None:
            continue
        expected = ctx.rates.rate_for(line.hsn_sac, inv.date)
        if expected is None:
            findings.append(
                Finding(
                    code="TAX_RATE_MISMATCH",
                    severity="info",
                    message=f"Line {i}: HSN/SAC {line.hsn_sac} is not in the rate table",
                    evidence={"line": str(i), "hsn_sac": line.hsn_sac},
                )
            )
        elif line.tax_rate != expected:
            findings.append(
                Finding(
                    code="TAX_RATE_MISMATCH",
                    severity="error",
                    message=(
                        f"Line {i}: {line.tax_rate}% charged; HSN/SAC {line.hsn_sac} "
                        f"is {expected}% on {inv.date}"
                    ),
                    evidence={
                        "line": str(i),
                        "hsn_sac": line.hsn_sac,
                        "charged": str(line.tax_rate),
                        "expected": str(expected),
                        "invoice_date": inv.date.isoformat(),
                    },
                )
            )
    return findings


def total_mismatch(inv: RuleInvoice, ctx: RuleContext) -> list[Finding]:
    tol = _tolerance(ctx)
    problems: dict[str, str] = {}
    for i, line in enumerate(inv.lines, start=1):
        if line.quantity is None or line.unit_price is None or line.amount is None:
            continue
        expected = money(line.quantity * line.unit_price)
        if abs(expected - line.amount) > tol:
            problems[f"line {i}"] = (
                f"{line.quantity} x {line.unit_price} = {expected}, not {line.amount}"
            )
    amounts = [line.amount for line in inv.lines]
    if inv.subtotal is not None and amounts and None not in amounts:
        lines_sum = sum((a for a in amounts if a is not None), ZERO)
        if abs(lines_sum - inv.subtotal) > tol:
            problems["subtotal"] = f"lines add up to {lines_sum}, not {inv.subtotal}"
    rated = [(line.amount, line.tax_rate) for line in inv.lines]
    taxes = (inv.cgst, inv.sgst, inv.igst)
    if rated and all(a is not None and r is not None for a, r in rated) and None not in taxes:
        expected_tax = sum((a * r / 100 for a, r in rated if a is not None and r is not None), ZERO)
        charged = sum((t for t in taxes if t is not None), ZERO)
        if abs(expected_tax - charged) > tol:
            problems["tax"] = f"tax should be {money(expected_tax)}, charged {charged}"
    parts = (inv.subtotal, inv.cgst, inv.sgst, inv.igst, inv.round_off, inv.total)
    if None not in parts:
        subtotal, cgst, sgst, igst, round_off, total = (p or ZERO for p in parts)
        if abs(subtotal + cgst + sgst + igst + round_off - total) > tol:
            problems["total"] = (
                f"subtotal + tax + round-off = {subtotal + cgst + sgst + igst + round_off}, "
                f"not {total}"
            )
        if abs(round_off) > Decimal(str(ctx.settings.round_off_max)):
            problems["round_off"] = f"round-off {round_off} is over {ctx.settings.round_off_max}"
        elif total != total.quantize(Decimal(1), rounding=ROUND_HALF_UP) and round_off != ZERO:
            problems["round_off"] = f"round-off applied but total {total} isn't whole rupees"
    if not problems:
        return []
    return [
        Finding(
            code="TOTAL_MISMATCH",
            severity="error",
            message="Amounts don't add up: " + "; ".join(problems.values()),
            evidence=problems,
        )
    ]


def field_missing(inv: RuleInvoice, ctx: RuleContext) -> list[Finding]:
    required = {
        "number": inv.number,
        "date": inv.date,
        "supplier_gstin": inv.supplier_gstin,
        "place_of_supply": inv.place_of_supply,
    }
    if not ctx.b2c:
        required["buyer_gstin"] = inv.buyer_gstin
    missing = [name for name, v in required.items() if v is None and name not in inv.unreadable]
    missing += [
        f"line {i} HSN/SAC"
        for i, line in enumerate(inv.lines, start=1)
        if not line.hsn_sac and f"lines.{i - 1}.hsn_sac" not in inv.unreadable
    ]
    if not missing:
        return []
    return [
        Finding(
            code="FIELD_MISSING",
            severity="error",
            message="Required by Rule 46 but missing: " + ", ".join(missing),
            evidence={"missing": ", ".join(missing)},
        )
    ]


def place_of_supply_suspect(inv: RuleInvoice, ctx: RuleContext) -> list[Finding]:
    if not inv.place_of_supply or not inv.buyer_state or inv.place_of_supply == inv.buyer_state:
        return []
    return [
        Finding(
            code="PLACE_OF_SUPPLY_SUSPECT",
            severity="warn",
            message=(
                f"Place of supply {inv.place_of_supply} differs from the buyer's state "
                f"{inv.buyer_state}"
            ),
            evidence={"place_of_supply": inv.place_of_supply, "buyer_state": inv.buyer_state},
        )
    ]


def date_suspect(inv: RuleInvoice, ctx: RuleContext) -> list[Finding]:
    """Week 3 covers the future date only; PO validity and payment date need matching."""
    if inv.date is None or inv.date <= ctx.as_of_date:
        return []
    return [
        Finding(
            code="DATE_SUSPECT",
            severity="warn",
            message=f"Invoice date {inv.date} is after {ctx.as_of_date}",
            evidence={"invoice_date": inv.date.isoformat(), "as_of": ctx.as_of_date.isoformat()},
        )
    ]


def financial_year(d: dt.date) -> int:
    """The year the financial year starts in (April to March)."""
    return d.year if d.month >= FY_START_MONTH else d.year - 1


def duplicate(inv: RuleInvoice, ctx: RuleContext) -> list[Finding]:
    """Exact duplicates: same file, or same supplier + number in one financial year.

    Remembers every invoice it sees in `ctx`, so run invoices in arrival order.
    Near-duplicates (new number, same items) need the matcher (week 4).
    """
    findings = []
    if inv.file_hash:
        first = ctx.seen_hashes.setdefault(inv.file_hash, inv.id)
        if first != inv.id:
            findings.append(
                Finding(
                    code="DUPLICATE",
                    severity="error",
                    message=f"Same file as invoice {first}",
                    evidence={"first": first, "file_hash": inv.file_hash},
                )
            )
    if inv.supplier_gstin and inv.number and inv.date:
        key = (inv.supplier_gstin, inv.number.strip().upper(), financial_year(inv.date))
        first = ctx.seen_numbers.setdefault(key, inv.id)
        if first != inv.id and not findings:
            findings.append(
                Finding(
                    code="DUPLICATE",
                    severity="error",
                    message=(
                        f"Invoice number {inv.number} from this supplier was already "
                        f"received this financial year ({first})"
                    ),
                    evidence={"first": first, "number": inv.number},
                )
            )
    return findings


WEEK3_CHECKS: tuple[Check, ...] = (
    gstin_invalid,
    tax_split_wrong,
    tax_rate_mismatch,
    total_mismatch,
    field_missing,
    place_of_supply_suspect,
    date_suspect,
    duplicate,
)
