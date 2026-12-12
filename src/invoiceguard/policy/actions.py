"""Status -> action and amounts (PLAN.md, Part 4.6). Demo, not tax advice.

This is the action table. The batch-level bounds (caps, confidence, review-by
dates) are in `bounds.py`; the legal basis of each row is in docs/policy.md.
Withholding GST from a supplier is a commercial practice that needs a term in
the vendor contract; GST law gives the buyer no such right.

| Status                | Action                | GST held        | Released             |
|-----------------------|-----------------------|-----------------|----------------------|
| MATCHED               | RELEASE_FULL          | 0               | outstanding          |
| NOT_IN_2B             | RELEASE_WITH_GST_HOLD | all the GST     | outstanding - hold   |
| SUPPLIER_3B_NOT_FILED | RELEASE_WITH_GST_HOLD | all the GST     | outstanding - hold   |
| TAX_MISMATCH          | RELEASE_WITH_GST_HOLD | the shortfall   | outstanding - hold   |
| DUPLICATE             | BLOCK                 | 0               | 0                    |
| WRONG_GSTIN           | ESCALATE              | 0               | 0 (a person decides) |
| CREDIT_NOTE           | ESCALATE              | 0               | 0 (amount changed)   |
| UNRESOLVED            | ESCALATE              | 0               | 0                    |

Outstanding is the invoice total minus what was already paid against it.
"""

from collections import defaultdict
from collections.abc import Iterable
from datetime import date

from pydantic import Field

from invoiceguard.domain import (
    Action,
    InvoiceStatus,
    Paise,
    PriorPayout,
    PurchaseInvoice,
    Record,
    normalise_invoice_number,
)

HOLD_ALL_GST = frozenset({InvoiceStatus.NOT_IN_2B, InvoiceStatus.SUPPLIER_3B_NOT_FILED})
ESCALATED = frozenset(
    {InvoiceStatus.WRONG_GSTIN, InvoiceStatus.CREDIT_NOTE, InvoiceStatus.UNRESOLVED}
)


# Short citations; docs/policy.md has the full basis and how each was checked.
S16_2_AA = "CGST Act s.16(2)(aa)"
S16_2_C = "CGST Act s.16(2)(c)"
R37A = "CGST Rules r.37A"
S16_2_180 = "CGST Act s.16(2) second proviso, r.37"
LEGAL_BASIS: dict[InvoiceStatus, str] = {
    InvoiceStatus.MATCHED: f"{S16_2_AA}, {S16_2_C}: conditions met on the run date",
    InvoiceStatus.NOT_IN_2B: f"{S16_2_AA}: invoice not furnished and communicated (GSTR-2B)",
    InvoiceStatus.SUPPLIER_3B_NOT_FILED: f"{S16_2_C}, {R37A}: supplier has not paid via GSTR-3B",
    InvoiceStatus.TAX_MISMATCH: f"{S16_2_AA}: credit limited to the tax shown in GSTR-2B",
    InvoiceStatus.DUPLICATE: "booked twice or paid already: no amount is owed",
    InvoiceStatus.WRONG_GSTIN: f"{S16_2_AA}: credit follows the supplier's GSTIN; a person checks",
    InvoiceStatus.CREDIT_NOTE: "a credit note changes the amount owed; a person checks",
    InvoiceStatus.UNRESOLVED: "not settled by rules or a verified proposal; a person decides",
}


class Decision(Record):
    """What one arm proposes for one invoice, before a person approves anything."""

    invoice_id: str
    status: InvoiceStatus
    action: Action
    hold_paise: Paise = Field(ge=0)
    release_paise: Paise = Field(ge=0)
    row_ids: tuple[str, ...] = ()
    note: str = ""  # which rule decided it, in a few words
    legal_basis: str = ""
    hold_review_by: date | None = None  # set by the policy bounds on every GST hold
    bounds: tuple[str, ...] = ()  # bounds that changed this decision (B3, B4, B5, B10)


def paid_so_far(payouts: Iterable[PriorPayout]) -> dict[tuple[str, str], Paise]:
    """Prior payouts summed by (vendor id, normalised invoice number)."""
    paid: dict[tuple[str, str], Paise] = defaultdict(int)
    for p in payouts:
        paid[(p.vendor_id, normalise_invoice_number(p.invoice_number))] += p.amount_paise
    return paid


def decide(
    inv: PurchaseInvoice,
    status: InvoiceStatus,
    *,
    paid: Paise,
    tax_short_paise: Paise = 0,
    row_ids: tuple[str, ...] = (),
    note: str = "",
) -> Decision:
    """Apply the action table. `tax_short_paise` is how much less tax 2B shows (>= 0)."""
    outstanding = max(0, inv.total_paise - paid)
    if status is InvoiceStatus.MATCHED:
        action, hold = Action.RELEASE_FULL, 0
    elif status in HOLD_ALL_GST:
        action, hold = Action.RELEASE_WITH_GST_HOLD, inv.tax_paise
    elif status is InvoiceStatus.TAX_MISMATCH:
        action, hold = Action.RELEASE_WITH_GST_HOLD, min(max(tax_short_paise, 0), inv.tax_paise)
    elif status is InvoiceStatus.DUPLICATE:
        action, hold = Action.BLOCK, 0
    else:
        assert status in ESCALATED, status
        action, hold = Action.ESCALATE, 0
    hold = min(hold, outstanding)  # B1: never hold more than is still owed
    release = outstanding - hold if action.value.startswith("RELEASE") else 0
    return Decision(
        invoice_id=inv.invoice_id,
        status=status,
        action=action,
        hold_paise=hold,
        release_paise=max(release, 0),
        row_ids=row_ids,
        note=note,
        legal_basis=LEGAL_BASIS[status],
    )
