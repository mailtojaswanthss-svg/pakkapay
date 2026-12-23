"""Deterministic matching of the purchase register against GSTR-2B (PLAN.md, Part 4.3).

The matcher settles what plain rules can settle and says so with reason codes.
Everything else is UNRESOLVED, with a short list of candidate 2B rows for the
resolver (Phase 4). It never guesses: a status other than UNRESOLVED is a claim
the tests check against the right answers on the development batches.

Order of checks for each invoice (the first that applies wins):
1. Books: booked twice (DUPLICATE), already paid in full (DUPLICATE), wrong GSTIN.
2. A credit note in 2B against this invoice number: CREDIT_NOTE. It changes what
   is owed, so it comes before every status that would release money. Any other
   problem found is listed in the reasons too.
   Then the 2B lookup by supplier GSTIN + normalised invoice number.
   - No row and nothing unclaimed from that supplier: NOT_IN_2B.
   - No row, but the supplier has unclaimed rows: UNRESOLVED (maybe a typo).
3. Row found: date or taxable value too far apart, more tax in 2B than billed,
   or the wrong tax heads: UNRESOLVED.
4. Supplier hasn't filed GSTR-3B by the run date: SUPPLIER_3B_NOT_FILED.
   This comes before a tax shortfall because then *all* the GST is at risk.
5. 2B shows less tax: TAX_MISMATCH.
6. Otherwise MATCHED (within the rounding tolerance).

Invoices are processed in invoice-id order and rows in row-id order, so the
result doesn't depend on the order the files list them in.
"""

from collections import defaultdict
from collections.abc import Collection
from difflib import SequenceMatcher

from invoiceguard.data_gen.files import BatchData
from invoiceguard.domain import (
    DocType,
    Gstr2bRow,
    InvoiceStatus,
    PriorPayout,
    PurchaseInvoice,
    Vendor,
    normalise_invoice_number,
    rupees,
)
from invoiceguard.matcher.models import BatchMatch, Candidate, MatchResult, Reason
from invoiceguard.rules.gstin import validate_gstin
from invoiceguard.settings import MatcherSettings

Key = tuple[str, str]  # (GSTIN or vendor id, normalised invoice number)
SIMILARITY_DIGITS = 3


class _Matcher:
    def __init__(self, data: BatchData, cfg: MatcherSettings, state_codes: Collection[str]):
        self.data = data
        self.cfg = cfg
        self.tolerance = rupees(cfg.amount_tolerance)
        self.state_codes = state_codes
        self.vendors = {v.vendor_id: v for v in data.vendors}
        self.filings = {f.supplier_gstin: f for f in data.filings}
        self.rows = sorted(data.gstr2b, key=lambda r: r.row_id)
        self.rows_by_number: dict[Key, list[Gstr2bRow]] = defaultdict(list)
        self.notes_by_original: dict[Key, list[Gstr2bRow]] = defaultdict(list)
        for row in self.rows:
            if row.doc_type is DocType.INVOICE:
                self.rows_by_number[_key(row.supplier_gstin, row.invoice_number)].append(row)
            elif row.original_invoice_number is not None:
                key = _key(row.supplier_gstin, row.original_invoice_number)
                self.notes_by_original[key].append(row)
        self.paid: dict[Key, list[PriorPayout]] = defaultdict(list)
        for payout in data.prior_payouts:
            self.paid[_key(payout.vendor_id, payout.invoice_number)].append(payout)
        self.claimed: set[str] = set()

    def run(self) -> BatchMatch:
        results: dict[str, MatchResult] = {}
        first_booking: dict[Key, str] = {}
        later: list[tuple[PurchaseInvoice, Reason]] = []
        for inv in sorted(self.data.register, key=lambda i: i.invoice_id):
            vendor = self.vendors[inv.vendor_id]
            book_key = _key(vendor.vendor_id, inv.invoice_number)
            screened = self._screen(inv, first_booking.get(book_key))
            first_booking.setdefault(book_key, inv.invoice_id)
            if screened is not None:
                results[inv.invoice_id] = screened
                continue
            found = self._unclaimed(vendor.gstin, inv.invoice_number)
            if len(found) != 1:
                later.append((inv, Reason.NUMBER_NOT_FOUND))
                continue
            self.claimed.add(found[0].row_id)
            results[inv.invoice_id] = self._compare(inv, vendor, found[0])

        # Pass 2, once every exact match has claimed its row.
        for inv, reason in later:
            vendor = self.vendors[inv.vendor_id]
            open_rows = self._open_rows(vendor.gstin)
            if notes := self._claim_notes(inv, vendor):
                why = reason if open_rows else Reason.NO_ROW_FOR_SUPPLIER
                results[inv.invoice_id] = _result(
                    inv,
                    InvoiceStatus.CREDIT_NOTE,
                    Reason.CREDIT_NOTE_AGAINST,
                    why,
                    row_ids=notes,
                )
            elif open_rows:
                results[inv.invoice_id] = self._unresolved(inv, (reason,))
            else:
                results[inv.invoice_id] = MatchResult(
                    invoice_id=inv.invoice_id,
                    status=InvoiceStatus.NOT_IN_2B,
                    reasons=(Reason.NO_ROW_FOR_SUPPLIER,),
                )
        for inv in self.data.register:
            result = results[inv.invoice_id]
            if result.status is InvoiceStatus.UNRESOLVED and not result.candidates:
                candidates = self._candidates(inv, self.vendors[inv.vendor_id])
                results[inv.invoice_id] = result.model_copy(update={"candidates": candidates})

        ordered = tuple(results[i] for i in sorted(results))
        unclaimed = tuple(r.row_id for r in self.rows if r.row_id not in self.claimed)
        return BatchMatch(batch=self.data.info.batch, results=ordered, unclaimed_row_ids=unclaimed)

    # --- step 1: the books alone ---------------------------------------------

    def _screen(self, inv: PurchaseInvoice, booked_as: str | None) -> MatchResult | None:
        if booked_as is not None:
            return _result(
                inv, InvoiceStatus.DUPLICATE, Reason.DUPLICATE_IN_BOOKS, related=booked_as
            )
        payouts = self.paid[_key(inv.vendor_id, inv.invoice_number)]
        if payouts and sum(p.amount_paise for p in payouts) >= inv.total_paise:
            ids = ",".join(sorted(p.payout_id for p in payouts))
            return _result(inv, InvoiceStatus.DUPLICATE, Reason.ALREADY_PAID, related=ids)
        vendor = self.vendors[inv.vendor_id]
        if not validate_gstin(inv.supplier_gstin, self.state_codes).valid:
            reason = Reason.GSTIN_CHECKSUM_FAILS
        elif inv.supplier_gstin != vendor.gstin:
            reason = Reason.GSTIN_NOT_VENDORS
        else:
            return None
        # The supply is still real: claim the vendor's own 2B row so it isn't
        # reported as a row nobody booked.
        found = self._unclaimed(vendor.gstin, inv.invoice_number)
        row_ids = (found[0].row_id,) if len(found) == 1 else ()
        self.claimed.update(row_ids)
        return _result(inv, InvoiceStatus.WRONG_GSTIN, reason, row_ids=row_ids)

    def _unclaimed(self, gstin: str, number: str) -> list[Gstr2bRow]:
        return [r for r in self.rows_by_number[_key(gstin, number)] if r.row_id not in self.claimed]

    # --- steps 3 to 6: an invoice and its 2B row -------------------------------

    def _compare(self, inv: PurchaseInvoice, vendor: Vendor, row: Gstr2bRow) -> MatchResult:
        reasons: list[Reason] = []
        if row.invoice_number != inv.invoice_number:
            reasons.append(Reason.NUMBER_NORMALISED)
        taxable_gap = row.taxable_paise - inv.taxable_paise
        tax_gap = row.tax_paise - inv.tax_paise
        date_gap = abs((row.invoice_date - inv.invoice_date).days)
        gaps = (taxable_gap, tax_gap)

        problems = []
        if date_gap > self.cfg.date_tolerance_days:
            problems.append(Reason.DATE_DIFFERS)
        if abs(taxable_gap) > self.tolerance:
            problems.append(Reason.TAXABLE_DIFFERS)
        if tax_gap > self.tolerance:
            problems.append(Reason.TAX_HIGHER_IN_2B)
        if not self._tax_heads_fit(inv, vendor):
            problems.append(Reason.TAX_HEADS_WRONG)
        filing = self.filings.get(vendor.gstin)
        not_filed = filing is None or not filing.gstr3b_filed_by(self.data.info.as_of)
        tax_short = tax_gap < -self.tolerance

        if notes := self._claim_notes(inv, vendor):
            if not_filed:
                problems.append(Reason.GSTR3B_NOT_FILED)
            if tax_short:
                problems.append(Reason.TAX_SHORT_IN_2B)
            return _result(
                inv,
                InvoiceStatus.CREDIT_NOTE,
                *reasons,
                Reason.CREDIT_NOTE_AGAINST,
                *problems,
                row_ids=(row.row_id, *notes),
                gaps=gaps,
            )
        if problems:
            return self._unresolved(inv, (*reasons, *problems), (row.row_id,), gaps)
        if not_filed:
            return _result(
                inv,
                InvoiceStatus.SUPPLIER_3B_NOT_FILED,
                *reasons,
                Reason.GSTR3B_NOT_FILED,
                row_ids=(row.row_id,),
                gaps=gaps,
            )
        if tax_short:
            return _result(
                inv,
                InvoiceStatus.TAX_MISMATCH,
                *reasons,
                Reason.TAX_SHORT_IN_2B,
                row_ids=(row.row_id,),
                gaps=gaps,
            )
        if taxable_gap or tax_gap or date_gap:
            reasons.append(Reason.WITHIN_TOLERANCE)
        return _result(
            inv,
            InvoiceStatus.MATCHED,
            *(reasons or [Reason.EXACT]),
            row_ids=(row.row_id,),
            gaps=gaps,
        )

    def _claim_notes(self, inv: PurchaseInvoice, vendor: Vendor) -> tuple[str, ...]:
        """Claim the open credit notes issued against this invoice number."""
        notes = tuple(
            n.row_id
            for n in self.notes_by_original[_key(vendor.gstin, inv.invoice_number)]
            if n.row_id not in self.claimed
        )
        self.claimed.update(notes)
        return notes

    def _tax_heads_fit(self, inv: PurchaseInvoice, vendor: Vendor) -> bool:
        """Within one state: CGST + SGST and no IGST. Between states: IGST only."""
        if vendor.state_code == inv.place_of_supply:
            return inv.igst_paise == 0 and inv.cgst_paise == inv.sgst_paise
        return inv.cgst_paise == 0 and inv.sgst_paise == 0

    # --- unresolved: hand candidates to the resolver -------------------------------

    def _open_rows(self, gstin: str) -> list[Gstr2bRow]:
        return [
            r
            for r in self.rows
            if r.supplier_gstin == gstin
            and r.doc_type is DocType.INVOICE
            and r.row_id not in self.claimed
        ]

    def _unresolved(
        self,
        inv: PurchaseInvoice,
        reasons: tuple[Reason, ...],
        row_ids: tuple[str, ...] = (),
        gaps: tuple[int, int] = (0, 0),
    ) -> MatchResult:
        return _result(inv, InvoiceStatus.UNRESOLVED, *reasons, row_ids=row_ids, gaps=gaps)

    def _candidates(self, inv: PurchaseInvoice, vendor: Vendor) -> tuple[Candidate, ...]:
        wanted = normalise_invoice_number(inv.invoice_number)
        found = []
        for row in self._open_rows(vendor.gstin):
            same = (
                abs(row.taxable_paise - inv.taxable_paise) <= self.tolerance
                and abs(row.tax_paise - inv.tax_paise) <= self.tolerance
            )
            ratio = SequenceMatcher(None, wanted, normalise_invoice_number(row.invoice_number))
            found.append(
                Candidate(
                    row_id=row.row_id,
                    same_amounts=same,
                    date_gap_days=abs((row.invoice_date - inv.invoice_date).days),
                    number_similarity=round(ratio.ratio(), SIMILARITY_DIGITS),
                )
            )
        found.sort(
            key=lambda c: (not c.same_amounts, -c.number_similarity, c.date_gap_days, c.row_id)
        )
        return tuple(found[: self.cfg.top_k_candidates])


def _key(scope: str, number: str) -> Key:
    return scope, normalise_invoice_number(number)


def _result(
    inv: PurchaseInvoice,
    status: InvoiceStatus,
    *reasons: Reason,
    row_ids: tuple[str, ...] = (),
    related: str | None = None,
    gaps: tuple[int, int] = (0, 0),
) -> MatchResult:
    """`gaps` is (taxable, tax) in paise, 2B minus books."""
    return MatchResult(
        invoice_id=inv.invoice_id,
        status=status,
        reasons=reasons,
        row_ids=row_ids,
        related=related,
        taxable_gap_paise=gaps[0],
        tax_gap_paise=gaps[1],
    )


def match_batch(data: BatchData, cfg: MatcherSettings, state_codes: Collection[str]) -> BatchMatch:
    """Match one batch. Pure: reads `data`, returns results, writes nothing."""
    return _Matcher(data, cfg, state_codes).run()
