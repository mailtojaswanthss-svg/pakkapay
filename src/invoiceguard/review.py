"""One uploaded invoice, end to end. The API (api.py) calls `review_file`.

    file -> extract -> human-extraction gate -> rules + PO, bank and history checks
         -> verdict on findings from OCR'd images -> risk score + top reasons
         -> plain-language explanations

Nothing here writes to the database or decides anything: store.py saves the
result, and only a human decision can approve an invoice (H5).
"""

import datetime as dt
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from invoiceguard.analysis import (
    Analysis,
    Analyzer,
    arrival_order,
    dataset_as_of,
    load_invoices,
    reconcile,
)
from invoiceguard.config import PROJECT_ROOT, load_settings, load_state_names
from invoiceguard.explain import explain
from invoiceguard.extraction.pipeline import extract, needs_human_extraction
from invoiceguard.extraction.schema import ExtractedInvoice
from invoiceguard.llm.base import LLMProvider
from invoiceguard.matching.data import MatchData
from invoiceguard.risk.features import features
from invoiceguard.risk.model import RiskModel, to_matrix
from invoiceguard.rules.engine import default_context
from invoiceguard.rules.types import RuleInvoice
from invoiceguard.settings import AppSettings
from invoiceguard.verdict import Verdict, judge

Status = Literal["needs_human_extraction", "needs_review", "approved", "rejected", "needs_fix"]
FLAG_AT = 0.5  # same threshold as the evaluation (evaluation/risk.py)
RISK_NOTE = (
    "Use this to rank invoices, not as an exact probability: it was calibrated on known "
    "suppliers and under-states risk for new ones (test-split ECE 0.133, risk_test.md)."
)
LINE_FIELDS = ("description", "hsn_sac", "quantity", "unit_price", "tax_rate", "amount")


class FieldOut(BaseModel):
    value: str | None
    confidence: float
    printed: str | None = None  # the text it was read from, before any repair
    note: str | None = None  # e.g. "gstin repaired: checksum fix"


class VerdictOut(BaseModel):
    label: Literal["misread", "real_error", "unsure"]
    reason: str
    readings: dict[str, tuple[str, str]]  # field: (OCR, second reading)


class FindingOut(BaseModel):
    code: str
    severity: Literal["error", "warn", "info"]
    message: str
    source: str
    explanation: str
    verdict: VerdictOut | None = None


class ReasonOut(BaseModel):
    feature: str
    label: str
    value: float
    push: float  # > 0 raised the risk, < 0 lowered it


class RiskOut(BaseModel):
    probability: float
    flagged: bool
    reasons: list[ReasonOut]
    note: str = RISK_NOTE


class MatchOut(BaseModel):
    supplier_id: str | None
    po_number: str | None
    po_match: str  # exact | suggested | none
    payment: str  # how the bank payment was matched, or "unpaid"
    payment_txns: list[str]


class Review(BaseModel):
    """Everything the reviewer sees for one upload."""

    id: str
    status: Status
    file_name: str
    file_hash: str
    engine: str
    fields: dict[str, FieldOut]
    lines: list[dict[str, str | None]]
    needs_human_extraction: list[str] = []
    findings: list[FindingOut] = []
    risk: RiskOut | None = None
    matching: MatchOut | None = None


@dataclass
class Reference:
    """The buyer's own records an upload is checked against (a generated dataset)."""

    data_dir: Path
    data: MatchData
    invoices: list[RuleInvoice]  # already received, in arrival order
    as_of: dt.date
    model: RiskModel | None  # None until `invoiceguard eval-risk` has saved one

    @classmethod
    def load(cls, data_dir: Path) -> "Reference":
        invoices = [RuleInvoice.from_domain(i) for i in arrival_order(load_invoices(data_dir))]
        try:
            model: RiskModel | None = RiskModel.load()
        except FileNotFoundError:
            model = None
        return cls(
            data_dir, MatchData.from_dataset(data_dir), invoices, dataset_as_of(data_dir), model
        )


def reference_from_settings(settings: AppSettings) -> Reference:
    return Reference.load(PROJECT_ROOT / settings.api.reference_data)


def _fields(read: ExtractedInvoice) -> dict[str, FieldOut]:
    out = {}
    for name in ExtractedInvoice.HEADER_FIELDS:
        fv = getattr(read, name)
        out[name] = FieldOut(
            value=None if fv.value is None else str(fv.value),
            confidence=fv.confidence,
            printed=fv.raw,
            note=fv.note,
        )
    return out


def _lines(read: ExtractedInvoice) -> list[dict[str, str | None]]:
    rows = []
    for line in read.lines:
        cells = {name: getattr(line, name).value for name in LINE_FIELDS}
        rows.append({k: None if v is None else str(v) for k, v in cells.items()})
    return rows


def check_invoice(
    inv: RuleInvoice, earlier: list[RuleInvoice], ref: Reference, settings: AppSettings
) -> Analysis:
    """Every check on `inv`, as if it arrived right after `earlier`.

    `earlier` is replayed first so the duplicate rule and the supplier history
    know about it; bank payments are shared out over all of them at once.
    """
    analyzer = Analyzer(
        ref.data,
        default_context(ref.as_of),
        settings,
        reconcile([*earlier, inv], ref.data, settings),
    )
    for prior in earlier:
        analyzer.analyze(prior)
    return analyzer.analyze(inv)


def _risk(analysis: Analysis, model: RiskModel | None, settings: AppSettings) -> RiskOut | None:
    if model is None:
        return None
    row = features(analysis, settings.risk)
    probability = float(model.probability(to_matrix([row]))[0])
    reasons = [ReasonOut(**vars(r)) for r in model.reasons(row)]
    return RiskOut(probability=probability, flagged=probability >= FLAG_AT, reasons=reasons)


def _matching(a: Analysis) -> MatchOut:
    return MatchOut(
        supplier_id=a.supplier_id,
        po_number=a.po.po.number if a.po.po else None,
        po_match=a.po.how,
        payment=a.payment.how,
        payment_txns=[t.id for t in a.payment.txns],
    )


def _verdict_out(v: Verdict | None) -> VerdictOut | None:
    return None if v is None else VerdictOut(label=v.label, reason=v.reason, readings=v.readings)


def review_file(
    path: Path,
    upload_id: str,
    file_name: str,
    file_hash: str,
    ref: Reference,
    uploads: list[RuleInvoice],
    second_reader: LLMProvider | None,
) -> tuple[Review, RuleInvoice | None]:
    """Check one file. Returns the review and, if the checks ran, what they ran on.

    `uploads` are earlier uploads that were checked; they count as history.
    """
    settings = load_settings()
    read = extract(path)
    review = Review(
        id=upload_id,
        status="needs_human_extraction",
        file_name=file_name,
        file_hash=file_hash,
        engine=read.engine,
        fields=_fields(read),
        lines=_lines(read),
    )
    gate = needs_human_extraction(read, settings.extraction.min_field_confidence)
    if gate:
        review.needs_human_extraction = gate
        return review, None
    inv = RuleInvoice.from_extracted(upload_id, read).model_copy(update={"file_hash": file_hash})
    # Reference invoices dated before this one, then every earlier upload.
    earlier = [r for r in ref.invoices if (r.date or dt.date.min) < (inv.date or dt.date.max)]
    analysis = check_invoice(inv, [*earlier, *uploads], ref, settings)
    verdicts: list[Verdict | None] = [None] * len(analysis.findings)
    if read.engine != "pdf_text" and second_reader is not None and analysis.findings:
        ctx = default_context(ref.as_of)
        verdicts = judge(path, read, inv, analysis.findings, second_reader, ctx, load_state_names())
    review.status = "needs_review"
    review.findings = [
        FindingOut(
            code=f.code,
            severity=f.severity,
            message=f.message,
            source=f.source,
            explanation=explain(f.code),
            verdict=_verdict_out(v),
        )
        for f, v in zip(analysis.findings, verdicts, strict=True)
    ]
    review.risk = _risk(analysis, ref.model, settings)
    review.matching = _matching(analysis)
    return review, inv


def summary(review: Review) -> dict[str, Any]:
    """The few fields the queue shows."""
    fields = review.fields
    return {
        "id": review.id,
        "status": review.status,
        "file_name": review.file_name,
        "supplier_gstin": fields["supplier_gstin"].value,
        "number": fields["invoice_number"].value,
        "total": fields["total"].value,
        "risk": review.risk.probability if review.risk else None,
        "errors": sum(f.severity == "error" for f in review.findings),
        "warnings": sum(f.severity == "warn" for f in review.findings),
    }
