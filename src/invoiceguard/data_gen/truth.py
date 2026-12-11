"""Ground-truth labels: the right answer for every invoice (PLAN.md, Part 4.2).

Labels live in their own files under `truth/`, and only the evaluation reads them.
The matcher, agent, verifier and policy never import this module, so they can't
peek at the answers.
"""

from enum import StrEnum
from pathlib import Path

from pydantic import Field

from invoiceguard.data_gen.files import read_csv, truth_path
from invoiceguard.domain import Action, Paise, Record


class CaseType(StrEnum):
    CLEAN = "clean"
    MISSING_2B = "missing_2b"
    GSTR1_NOT_3B = "gstr1_not_3b"
    INVOICE_NUMBER_TYPO = "invoice_number_typo"
    ROUNDING_GAP = "rounding_gap"
    TAX_MISMATCH = "tax_mismatch"
    DUPLICATE = "duplicate"
    WRONG_GSTIN = "wrong_gstin"
    SPLIT_OR_CREDIT_NOTE = "split_or_credit_note"


class Variant(StrEnum):
    """`seen` forms appear in every batch; `unseen` forms only in the held-out batch."""

    SEEN = "seen"
    UNSEEN = "unseen"


class TrueStatus(StrEnum):
    MATCHED = "MATCHED"
    NOT_IN_2B = "NOT_IN_2B"
    SUPPLIER_3B_NOT_FILED = "SUPPLIER_3B_NOT_FILED"
    TAX_MISMATCH = "TAX_MISMATCH"
    DUPLICATE = "DUPLICATE"
    WRONG_GSTIN = "WRONG_GSTIN"
    CREDIT_NOTE = "CREDIT_NOTE"


class GroundTruth(Record):
    invoice_id: str
    batch: int
    case_type: CaseType
    variant: Variant
    detail: str  # which form of the case, e.g. "letter_for_digit"
    related_invoice_id: str | None = None  # the original, for duplicates
    true_row_ids: tuple[str, ...] = ()  # the GSTR-2B rows that belong to this invoice
    correct_status: TrueStatus
    correct_action: Action
    correct_hold_paise: Paise = Field(ge=0)  # GST to hold back
    correct_release_paise: Paise = Field(ge=0)  # money to release in this run
    itc_at_risk_paise: Paise = Field(ge=0)  # input tax credit that isn't safe yet


class Gstr2bOnlyTruth(Record):
    """A 2B row with no invoice in the books: listed as an exception, never paid."""

    row_id: str
    batch: int


# The one right answer per case. Amounts are worked out per invoice by the generator.
CASE_ANSWERS: dict[CaseType, tuple[TrueStatus, Action]] = {
    CaseType.CLEAN: (TrueStatus.MATCHED, Action.RELEASE_FULL),
    CaseType.MISSING_2B: (TrueStatus.NOT_IN_2B, Action.RELEASE_WITH_GST_HOLD),
    CaseType.GSTR1_NOT_3B: (TrueStatus.SUPPLIER_3B_NOT_FILED, Action.RELEASE_WITH_GST_HOLD),
    CaseType.INVOICE_NUMBER_TYPO: (TrueStatus.MATCHED, Action.RELEASE_FULL),
    CaseType.ROUNDING_GAP: (TrueStatus.MATCHED, Action.RELEASE_FULL),
    CaseType.TAX_MISMATCH: (TrueStatus.TAX_MISMATCH, Action.RELEASE_WITH_GST_HOLD),
    CaseType.DUPLICATE: (TrueStatus.DUPLICATE, Action.BLOCK),
    CaseType.WRONG_GSTIN: (TrueStatus.WRONG_GSTIN, Action.ESCALATE),
    # Split rows that add up are a match; a credit note is overridden to
    # (CREDIT_NOTE, ESCALATE) by the generator, because the amount owed changes.
    CaseType.SPLIT_OR_CREDIT_NOTE: (TrueStatus.MATCHED, Action.RELEASE_FULL),
}


def load_labels(root: Path, batch: int) -> list[GroundTruth]:
    """The right answers for a batch. Only the evaluation calls this."""
    return read_csv(truth_path(root, batch, "labels"), GroundTruth)


def load_gstr2b_only(root: Path, batch: int) -> list[Gstr2bOnlyTruth]:
    return read_csv(truth_path(root, batch, "gstr2b_only"), Gstr2bOnlyTruth)
