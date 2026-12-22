"""The hard bounds on money (PLAN.md, Part 5). Demo, not tax advice.

Two jobs, kept apart on purpose:
- `apply_bounds` turns a batch of decisions into ones that respect the bounds:
  anything that would break one is escalated to a person, never paid.
- `violations` checks a batch of decisions against every bound and lists what
  is broken. The policy runs it on its own output, and the payout executor
  (Phase 9) runs it again just before money moves, so a bug in one layer can't
  pay out on its own.

| #   | Bound                                                          | Where            |
|-----|----------------------------------------------------------------|------------------|
| B1  | Never release more than outstanding (total - prior payouts)     | `decide`, checked |
| B2  | A hold covers GST only; the taxable value is never held         | `decide`, checked |
| B3  | Per-vendor release cap per batch: the rest escalates             | `apply_bounds`    |
| B4  | Per-batch release cap: the rest escalates                        | `apply_bounds`    |
| B5  | A model's status below the confidence threshold never releases   | `apply_bounds`    |
| B9  | BLOCK releases and holds nothing                                 | `decide`, checked |
| B10 | A hold whose review-by date has passed escalates                 | `apply_bounds`    |

B6 to B8 (kill switch, idempotency, only a person approves) and B11 (a large
release needs two people) belong to the approval queue and the executor.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta

from invoiceguard.domain import Action, InvoiceStatus, Paise, PurchaseInvoice, rupees
from invoiceguard.policy.actions import Decision
from invoiceguard.settings import AppSettings

B1, B2, B3, B4, B5, B9, B10 = "B1", "B2", "B3", "B4", "B5", "B9", "B10"
B11 = "B11"
RELEASES = frozenset({Action.RELEASE_FULL, Action.RELEASE_WITH_GST_HOLD})


@dataclass(frozen=True)
class Rules:
    vendor_cap: Paise
    batch_cap: Paise
    hold_review_days: int
    min_confidence: float
    second_approval_above: Paise

    @classmethod
    def from_settings(cls, cfg: AppSettings) -> "Rules":
        return cls(
            vendor_cap=rupees(cfg.policy.per_vendor_release_cap),
            batch_cap=rupees(cfg.policy.per_batch_release_cap),
            hold_review_days=cfg.policy.hold_review_days,
            min_confidence=cfg.verifier.min_confidence,
            second_approval_above=rupees(cfg.policy.second_approval_above),
        )


def review_by(inv: PurchaseInvoice, rules: Rules) -> date:
    """When a GST hold must be looked at again: before s.16(2)'s 180 days run out."""
    return inv.invoice_date + timedelta(days=rules.hold_review_days)


def _escalate(d: Decision, bound: str, why: str, status: InvoiceStatus | None = None) -> Decision:
    return d.model_copy(
        update={
            "status": status or d.status,
            "action": Action.ESCALATE,
            "hold_paise": 0,
            "release_paise": 0,
            "hold_review_by": None,
            "note": f"{d.note}; {bound}: {why}" if d.note else f"{bound}: {why}",
            "bounds": (*d.bounds, bound),
        }
    )


def apply_bounds(
    decisions: Iterable[Decision],
    invoices: Mapping[str, PurchaseInvoice],
    *,
    rules: Rules,
    as_of: date,
    confidence: Mapping[str, float],
) -> tuple[Decision, ...]:
    """The decisions, with every one that would break B3, B4, B5 or B10 escalated.

    `confidence` holds the model's confidence for decisions that rest on a model
    proposal. Caps are filled in invoice-id order, so the result doesn't depend
    on the order decisions arrive in. Escalating only ever lowers a release.
    """
    out: list[Decision] = []
    by_vendor: dict[str, Paise] = defaultdict(int)
    batch_total = 0
    for d in sorted(decisions, key=lambda x: x.invoice_id):
        inv = invoices[d.invoice_id]
        if d.action in RELEASES and confidence.get(d.invoice_id, 1.0) < rules.min_confidence:
            why = (
                f"model confidence {confidence[d.invoice_id]:.2f} below {rules.min_confidence:.2f}"
            )
            d = _escalate(d, B5, why, InvoiceStatus.UNRESOLVED)
        if d.hold_paise:
            due = review_by(inv, rules)
            if due <= as_of:
                d = _escalate(d, B10, f"hold review was due {due}")
            else:
                d = d.model_copy(update={"hold_review_by": due})
        if d.action in RELEASES:
            if by_vendor[inv.vendor_id] + d.release_paise > rules.vendor_cap:
                d = _escalate(d, B3, "vendor release cap for this batch reached")
            elif batch_total + d.release_paise > rules.batch_cap:
                d = _escalate(d, B4, "batch release cap reached")
            else:
                by_vendor[inv.vendor_id] += d.release_paise
                batch_total += d.release_paise
        out.append(d)
    return tuple(out)


def violations(
    decisions: Iterable[Decision],
    invoices: Mapping[str, PurchaseInvoice],
    paid: Mapping[str, Paise],
    *,
    rules: Rules,
    as_of: date,
) -> list[str]:
    """Every bound a batch of decisions breaks, one line each. Empty means safe.

    `paid` is what was already paid against each invoice id. This re-derives
    every bound from the invoices alone; it does not trust how a decision was made.
    """
    found: list[str] = []
    by_vendor: dict[str, Paise] = defaultdict(int)
    batch_total = 0
    for d in decisions:
        inv = invoices[d.invoice_id]
        outstanding = max(0, inv.total_paise - paid.get(d.invoice_id, 0))
        if d.release_paise + d.hold_paise > outstanding:
            found.append(f"{B1} {d.invoice_id}: release + hold exceed the outstanding amount")
        if d.hold_paise > inv.tax_paise:
            found.append(f"{B2} {d.invoice_id}: hold is more than the GST")
        if d.action in RELEASES and d.release_paise < outstanding - inv.tax_paise:
            found.append(f"{B2} {d.invoice_id}: part of the taxable value is held")
        if d.action not in RELEASES and (d.release_paise or d.hold_paise):
            bound = B9 if d.action is Action.BLOCK else B1
            found.append(f"{bound} {d.invoice_id}: {d.action.value} moves money")
        if d.hold_paise and review_by(inv, rules) <= as_of:
            found.append(f"{B10} {d.invoice_id}: hold past its review-by date")
        by_vendor[inv.vendor_id] += d.release_paise
        batch_total += d.release_paise
    found += [
        f"{B3} {vendor}: released more than the vendor cap"
        for vendor, total in sorted(by_vendor.items())
        if total > rules.vendor_cap
    ]
    if batch_total > rules.batch_cap:
        found.append(f"{B4}: released more than the batch cap")
    return found
