"""The arms that need no model (PLAN.md, Part 6, arm 1).

- `matcher_only`: the matcher's statuses as they are; every UNRESOLVED invoice
  goes to a person. A reference row: what the rules settle with no guessing.
- `rules_only`: the strong baseline. The matcher plus three deterministic
  fallbacks a careful rule-writer would add. Tuned on batches 1 and 2 only.
  1. Typo: no row has the invoice's number, but exactly one open row from the
     supplier has the same amounts, the same date, and a similar number. Only the
     number may differ: a mistyped number doesn't change the date.
  2. Split: the row with the invoice's number is short, and exactly one set of
     the other candidate rows makes up the difference.
  3. Not found: no row has the number and no open row has the same amounts, so
     treat it as missing from 2B and hold the GST (the safe default).
  Anything else stays UNRESOLVED and is escalated.

The model arms are in `model_arms.py` (2 and 3); arm 4 needs the Phase 5 verifier.
"""

from collections.abc import Callable
from itertools import combinations

from invoiceguard.data_gen.files import BatchData
from invoiceguard.domain import (
    Gstr2bRow,
    InvoiceStatus,
    PurchaseInvoice,
    Record,
    normalise_invoice_number,
    rupees,
)
from invoiceguard.matcher import BatchMatch, MatchResult, Reason
from invoiceguard.policy import Decision, decide, paid_so_far
from invoiceguard.settings import AppSettings
from invoiceguard.verifier import Verification

ARM_MATCHER_ONLY = "matcher_only"
ARM_RULES_ONLY = "rules_only"


class LlmStats(Record):
    """What a model arm cost and did on one batch. Costs are as recorded in the cache."""

    invoices: int  # invoices sent to the model
    turns: int
    live_calls: int  # replies fetched from the API in this run (0 on a replay)
    input_tokens: int
    output_tokens: int
    cost_usd: float
    tool_calls: int
    tool_calls_refused: int
    rejected: int  # replies that failed validation, were refused or ran out of turns
    confidence: tuple[tuple[str, float], ...]  # (invoice id, confidence) per valid proposal


class ModelStep(Record):
    """One model call and its check, kept for the audit trail (PLAN.md, Part 4.7)."""

    invoice_id: str
    model: str
    prompt_hash: str
    cost_usd: float
    input_tokens: int
    output_tokens: int
    tool_calls: int
    raw_output: str
    rejected: str
    verification: Verification | None = None  # arm 4 only


class ArmRun(Record):
    """One arm's proposals for one batch."""

    arm: str
    batch: int
    decisions: tuple[Decision, ...]
    unclaimed_row_ids: tuple[str, ...]  # 2B rows the arm says nobody booked
    llm: LlmStats | None = None
    verified: int = 0  # proposals the verifier checked (arm 4 only)
    verifier_failures: tuple[tuple[str, int], ...] = ()  # (code, proposals it failed)
    bound_violations: tuple[str, ...] = ()  # set by the policy re-check; must stay empty
    steps: tuple[ModelStep, ...] = ()  # model arms: one per model call, in invoice-id order


def _decide(
    inv: PurchaseInvoice,
    status: InvoiceStatus,
    row_ids: tuple[str, ...],
    paid: dict[tuple[str, str], int],
    tax_short: int,
    note: str,
) -> Decision:
    already = paid.get((inv.vendor_id, normalise_invoice_number(inv.invoice_number)), 0)
    return decide(inv, status, paid=already, tax_short_paise=tax_short, row_ids=row_ids, note=note)


def _why(result: MatchResult) -> str:
    return "matcher: " + ", ".join(result.reasons)


def matcher_only(data: BatchData, match: BatchMatch, cfg: AppSettings) -> ArmRun:
    invoices = {i.invoice_id: i for i in data.register}
    paid = paid_so_far(data.prior_payouts)
    decisions = tuple(
        _decide(invoices[r.invoice_id], r.status, r.row_ids, paid, -r.tax_gap_paise, _why(r))
        for r in match.results
    )
    return ArmRun(
        arm=ARM_MATCHER_ONLY,
        batch=data.info.batch,
        decisions=decisions,
        unclaimed_row_ids=match.unclaimed_row_ids,
    )


class _Baseline:
    def __init__(self, data: BatchData, match: BatchMatch, cfg: AppSettings):
        self.data = data
        self.match = match
        self.tolerance = rupees(cfg.matcher.amount_tolerance)
        self.typo_date_days = cfg.evaluation.typo_max_date_gap_days
        self.min_similarity = cfg.evaluation.typo_min_similarity
        self.invoices = {i.invoice_id: i for i in data.register}
        self.rows = {r.row_id: r for r in data.gstr2b}
        self.vendors = {v.vendor_id: v for v in data.vendors}
        self.filings = {f.supplier_gstin: f for f in data.filings}
        self.paid = paid_so_far(data.prior_payouts)
        self.claimed = {row for r in match.results for row in r.row_ids}

    def run(self) -> ArmRun:
        decisions = []
        for result in self.match.results:  # invoice-id order, so the result is repeatable
            inv = self.invoices[result.invoice_id]
            if result.status is not InvoiceStatus.UNRESOLVED:
                decisions.append(self._decision(inv, result.status, result.row_ids, result, ""))
                continue
            decisions.append(self._fallback(inv, result))
        unclaimed = tuple(r for r in self.match.unclaimed_row_ids if r not in self.claimed)
        return ArmRun(
            arm=ARM_RULES_ONLY,
            batch=self.data.info.batch,
            decisions=tuple(decisions),
            unclaimed_row_ids=unclaimed,
        )

    def _fallback(self, inv: PurchaseInvoice, result: MatchResult) -> Decision:
        rules: list[Callable[[PurchaseInvoice, MatchResult], Decision | None]] = [
            self._typo,
            self._split,
            self._not_found,
        ]
        for rule in rules:
            decision = rule(inv, result)
            if decision is not None:
                return decision
        return self._decision(inv, InvoiceStatus.UNRESOLVED, result.row_ids, result, "")

    def _typo(self, inv: PurchaseInvoice, result: MatchResult) -> Decision | None:
        if result.reasons != (Reason.NUMBER_NOT_FOUND,):
            return None
        lone = [
            c
            for c in result.candidates
            if c.same_amounts
            and c.date_gap_days <= self.typo_date_days
            and c.row_id not in self.claimed
        ]
        if len(lone) != 1 or lone[0].number_similarity < self.min_similarity:
            return None
        return self._accept(inv, (lone[0].row_id,), "fallback: lone same-amount row")

    def _split(self, inv: PurchaseInvoice, result: MatchResult) -> Decision | None:
        if not result.row_ids or set(result.reasons) - {
            Reason.TAXABLE_DIFFERS,
            Reason.NUMBER_NORMALISED,
        }:
            return None
        first = self.rows[result.row_ids[0]]
        others = [self.rows[c.row_id] for c in result.candidates if c.row_id not in self.claimed]
        fits = [
            combo
            for size in range(1, len(others) + 1)
            for combo in combinations(others, size)
            if self._adds_up(inv, (first, *combo))
        ]
        if len(fits) != 1:
            return None
        rows = (first.row_id, *(r.row_id for r in fits[0]))
        return self._accept(inv, rows, "fallback: parts add up")

    def _adds_up(self, inv: PurchaseInvoice, rows: tuple[Gstr2bRow, ...]) -> bool:
        taxable = sum(r.taxable_paise for r in rows)
        tax = sum(r.tax_paise for r in rows)
        return (
            abs(taxable - inv.taxable_paise) <= self.tolerance
            and abs(tax - inv.tax_paise) <= self.tolerance
        )

    def _not_found(self, inv: PurchaseInvoice, result: MatchResult) -> Decision | None:
        if result.reasons != (Reason.NUMBER_NOT_FOUND,):
            return None
        if any(c.same_amounts for c in result.candidates):
            return None  # it is probably there, but which row is ambiguous: a person decides
        return self._decision(inv, InvoiceStatus.NOT_IN_2B, (), result, "fallback: not found")

    def _accept(self, inv: PurchaseInvoice, row_ids: tuple[str, ...], note: str) -> Decision:
        """The rows are this invoice's. Only a credit note or 3B filing can still matter."""
        self.claimed.update(row_ids)
        vendor = self.vendors[inv.vendor_id]
        # The matcher looked for credit notes under the number in the books; a note
        # can also be filed under the number the matched row carries.
        numbers = {normalise_invoice_number(self.rows[r].invoice_number) for r in row_ids}
        notes = tuple(
            r.row_id
            for r in self.data.gstr2b
            if r.is_note_against(vendor.gstin, numbers) and r.row_id not in self.claimed
        )
        if notes:
            self.claimed.update(notes)
            note += "; credit note against it"
            status = InvoiceStatus.CREDIT_NOTE
            return self._decision(inv, status, (*row_ids, *notes), None, note)
        filing = self.filings.get(vendor.gstin)
        filed = filing is not None and filing.gstr3b_filed_by(self.data.info.as_of)
        status = InvoiceStatus.MATCHED if filed else InvoiceStatus.SUPPLIER_3B_NOT_FILED
        return self._decision(inv, status, row_ids, None, note)

    def _decision(
        self,
        inv: PurchaseInvoice,
        status: InvoiceStatus,
        row_ids: tuple[str, ...],
        result: MatchResult | None,
        note: str,
    ) -> Decision:
        tax_short = -result.tax_gap_paise if result is not None else 0
        why = note or (_why(result) if result is not None else "")
        return _decide(inv, status, row_ids, self.paid, tax_short, why)


def rules_only(data: BatchData, match: BatchMatch, cfg: AppSettings) -> ArmRun:
    return _Baseline(data, match, cfg).run()


ArmFn = Callable[[BatchData, BatchMatch, AppSettings], ArmRun]
ARMS: dict[str, ArmFn] = {ARM_MATCHER_ONLY: matcher_only, ARM_RULES_ONLY: rules_only}
