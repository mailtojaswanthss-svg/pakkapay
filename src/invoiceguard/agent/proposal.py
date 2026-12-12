"""What the resolver may say about one invoice (PLAN.md, Part 4.1 and 4.4).

There is no free text: every field is an enum, an id, a number or a value quoted
from the data, so code (the Phase 5 verifier) can check all of it. The model's
reply is checked again here with `ResolverProposal.model_validate`, even though
the API was asked for this schema, because a schema in a request is a request.
"""

from enum import StrEnum
from typing import Any

from pydantic import Field

from invoiceguard.domain import InvoiceStatus, Record


class ProposedStatus(StrEnum):
    MATCHED = "MATCHED"  # one 2B row is this invoice (exact, rounding or a typo)
    SPLIT_MATCH = "SPLIT_MATCH"  # several 2B rows add up to this invoice
    CREDIT_NOTE_MATCH = "CREDIT_NOTE_MATCH"  # a credit note in 2B reduces this invoice
    NOT_IN_2B = "NOT_IN_2B"
    SUPPLIER_3B_NOT_FILED = "SUPPLIER_3B_NOT_FILED"
    TAX_MISMATCH = "TAX_MISMATCH"  # the row is this invoice but carries less tax
    DUPLICATE = "DUPLICATE"  # booked or paid before
    WRONG_GSTIN = "WRONG_GSTIN"
    CANNOT_DECIDE = "CANNOT_DECIDE"


class EvidenceField(StrEnum):
    INVOICE_NUMBER = "INVOICE_NUMBER"
    INVOICE_DATE = "INVOICE_DATE"
    TAXABLE = "TAXABLE"
    TAX = "TAX"
    SUPPLIER_GSTIN = "SUPPLIER_GSTIN"
    ORIGINAL_INVOICE_NUMBER = "ORIGINAL_INVOICE_NUMBER"
    GSTR3B_FILED_ON = "GSTR3B_FILED_ON"
    PRIOR_PAYOUT = "PRIOR_PAYOUT"


class ReasonCode(StrEnum):
    EXACT_AGREEMENT = "EXACT_AGREEMENT"
    ROUNDING_GAP = "ROUNDING_GAP"
    NUMBER_TYPO = "NUMBER_TYPO"
    PARTS_ADD_UP = "PARTS_ADD_UP"
    CREDIT_NOTE_REFERENCES_INVOICE = "CREDIT_NOTE_REFERENCES_INVOICE"
    NO_ROW_FOUND = "NO_ROW_FOUND"
    GSTR3B_MISSING = "GSTR3B_MISSING"
    TAX_SHORT_IN_2B = "TAX_SHORT_IN_2B"
    BOOKED_OR_PAID_BEFORE = "BOOKED_OR_PAID_BEFORE"
    GSTIN_NOT_VENDORS = "GSTIN_NOT_VENDORS"
    AMBIGUOUS = "AMBIGUOUS"


class Evidence(Record):
    """One field compared: the invoice's value and a 2B row's (or filing's) value."""

    field: EvidenceField
    invoice_value: str
    row_id: str  # a 2B row id, or "" when the evidence is not about a row
    row_value: str


class ResolverProposal(Record):
    invoice_id: str
    proposed_status: ProposedStatus
    matched_row_ids: list[str]
    evidence: list[Evidence]
    reason_code: ReasonCode
    confidence: float = Field(ge=0, le=1)  # self-reported; not calibrated (Part 0, #11)


# Matched and split rows are both "the rows are this invoice" for the policy.
_TO_STATUS = {
    ProposedStatus.MATCHED: InvoiceStatus.MATCHED,
    ProposedStatus.SPLIT_MATCH: InvoiceStatus.MATCHED,
    ProposedStatus.CREDIT_NOTE_MATCH: InvoiceStatus.CREDIT_NOTE,
    ProposedStatus.NOT_IN_2B: InvoiceStatus.NOT_IN_2B,
    ProposedStatus.SUPPLIER_3B_NOT_FILED: InvoiceStatus.SUPPLIER_3B_NOT_FILED,
    ProposedStatus.TAX_MISMATCH: InvoiceStatus.TAX_MISMATCH,
    ProposedStatus.DUPLICATE: InvoiceStatus.DUPLICATE,
    ProposedStatus.WRONG_GSTIN: InvoiceStatus.WRONG_GSTIN,
    ProposedStatus.CANNOT_DECIDE: InvoiceStatus.UNRESOLVED,
}


def to_invoice_status(status: ProposedStatus) -> InvoiceStatus:
    return _TO_STATUS[status]


# Keywords the structured-output API doesn't accept. Pydantic still checks them
# when the reply is validated, so dropping them from the request loses nothing.
_UNSUPPORTED = frozenset({"minimum", "maximum", "minLength", "maxLength", "title", "default"})


def _strip(node: Any) -> Any:
    if isinstance(node, dict):
        return {k: _strip(v) for k, v in node.items() if k not in _UNSUPPORTED}
    if isinstance(node, list):
        return [_strip(v) for v in node]
    return node


def api_schema() -> dict[str, Any]:
    """The JSON schema sent to the API (and hashed into the cache key)."""
    schema: dict[str, Any] = _strip(ResolverProposal.model_json_schema())
    return schema
