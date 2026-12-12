"""Small hand-built batches for tests: two vendors, one period, readable numbers."""

from datetime import date, timedelta
from decimal import Decimal

from invoiceguard.agent.limits import CallGuard
from invoiceguard.data_gen.files import BatchData
from invoiceguard.domain import (
    BatchInfo,
    Buyer,
    DocType,
    Gstr2bRow,
    PriorPayout,
    PurchaseInvoice,
    SupplierFiling,
    Vendor,
    rupees,
    tax_split,
)
from invoiceguard.rules.gstin import make_gstin
from invoiceguard.settings import UsageLimits

BUYER_STATE = "33"
PERIOD = "2026-04"
DAY = date(2026, 4, 10)
AS_OF = date(2026, 5, 20)
TAXABLE = rupees(10_000)
RATE = Decimal(18)

V_IN = Vendor(
    vendor_id="V1", name="Local Traders", gstin=make_gstin("33", "AAAPL1234C"), state_code="33"
)
V_OUT = Vendor(
    vendor_id="V2", name="Far Mills", gstin=make_gstin("27", "AABCF5678D"), state_code="27"
)
OTHER_VALID_GSTIN = make_gstin("33", "AAAPZ9999Q")
BAD_CHECKSUM_GSTIN = V_IN.gstin[:-1] + ("A" if V_IN.gstin[-1] != "A" else "B")

Heads = tuple[int, int, int]


def heads_for(vendor: Vendor, taxable: int) -> Heads:
    return tax_split(taxable, RATE, intra_state=vendor.state_code == BUYER_STATE)


def invoice(
    inv_id: str,
    number: str,
    vendor: Vendor = V_IN,
    *,
    taxable: int = TAXABLE,
    heads: Heads | None = None,
    day: date = DAY,
    gstin: str | None = None,
) -> PurchaseInvoice:
    cgst, sgst, igst = heads or heads_for(vendor, taxable)
    return PurchaseInvoice(
        invoice_id=inv_id,
        batch=1,
        vendor_id=vendor.vendor_id,
        supplier_gstin=gstin or vendor.gstin,
        invoice_number=number,
        invoice_date=day,
        place_of_supply=BUYER_STATE,
        hsn="8471",
        taxable_paise=taxable,
        cgst_paise=cgst,
        sgst_paise=sgst,
        igst_paise=igst,
        total_paise=taxable + cgst + sgst + igst,
    )


def row(
    row_id: str,
    number: str,
    vendor: Vendor = V_IN,
    *,
    taxable: int = TAXABLE,
    heads: Heads | None = None,
    day: date = DAY,
    credit_note_for: str | None = None,
) -> Gstr2bRow:
    cgst, sgst, igst = heads or heads_for(vendor, taxable)
    return Gstr2bRow(
        row_id=row_id,
        batch=1,
        return_period=PERIOD,
        supplier_gstin=vendor.gstin,
        doc_type=DocType.CREDIT_NOTE if credit_note_for else DocType.INVOICE,
        invoice_number=number,
        invoice_date=day,
        original_invoice_number=credit_note_for,
        place_of_supply=BUYER_STATE,
        taxable_paise=taxable,
        cgst_paise=cgst,
        sgst_paise=sgst,
        igst_paise=igst,
    )


def filing(vendor: Vendor, gstr3b_on: date | None = AS_OF - timedelta(days=5)) -> SupplierFiling:
    return SupplierFiling(
        batch=1,
        supplier_gstin=vendor.gstin,
        return_period=PERIOD,
        gstr1_filed_on=AS_OF - timedelta(days=10),
        gstr3b_filed_on=gstr3b_on,
    )


def payout(amount: int, number: str = "INV-1") -> PriorPayout:
    return PriorPayout(
        payout_id="P1",
        batch=1,
        vendor_id=V_IN.vendor_id,
        invoice_number=number,
        amount_paise=amount,
        paid_on=DAY + timedelta(days=5),
    )


def batch(
    register: list[PurchaseInvoice],
    rows: list[Gstr2bRow],
    filings: list[SupplierFiling] | None = None,
    payouts: list[PriorPayout] | None = None,
) -> BatchData:
    return BatchData(
        info=BatchInfo(batch=1, return_period=PERIOD, as_of=AS_OF, heldout=False),
        buyer=Buyer(name="Demo Buyer", gstin=make_gstin("33", "AAACB1111E"), state_code="33"),
        vendors=[V_IN, V_OUT],
        register=register,
        gstr2b=rows,
        filings=filings if filings is not None else [filing(V_IN), filing(V_OUT)],
        prior_payouts=payouts or [],
    )


class FakeClock:
    """Time that moves only when something sleeps, so rate-limit waits take no real time."""

    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def fast_guard(limits: UsageLimits) -> CallGuard:
    clock = FakeClock()
    return CallGuard(limits, clock=clock, sleep=clock.sleep)
