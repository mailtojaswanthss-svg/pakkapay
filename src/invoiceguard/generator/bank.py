"""Bank payments for invoices, with realistic noise: late, split, vague references, unpaid."""

import random
from datetime import timedelta
from decimal import Decimal

from invoiceguard.domain import BankTxn, Invoice, money

PAYMENT_DELAY_DAYS = (7, 45)
SPLIT_PAYMENT_SHARE = 0.10
COUNTERPARTY_MAX_LEN = 20  # bank statements truncate names


def _reference(rng: random.Random, invoice: Invoice) -> str:
    """Bank references vary; about a quarter don't mention the invoice number."""
    utr = "".join(rng.choices("0123456789", k=12))
    short_name = invoice.supplier.name.split()[0].upper()
    styles = [
        f"NEFT/{utr}/{invoice.number}",
        f"IMPS-{short_name}-{invoice.number}",
        f"{invoice.number}",
        f"RTGS {utr} {short_name}",  # no invoice number
    ]
    return rng.choice(styles)


def counterparty(invoice: Invoice) -> str:
    return invoice.supplier.name.upper()[:COUNTERPARTY_MAX_LEN]


def make_payments(
    rng: random.Random, invoices: list[Invoice], payment_probability: float
) -> tuple[list[BankTxn], dict[str, list[str]]]:
    """Return transactions and invoice id → transaction ids."""
    txns: list[BankTxn] = []
    paid: dict[str, list[str]] = {}
    for invoice in invoices:
        if rng.random() >= payment_probability:
            continue
        pay_date = invoice.date + timedelta(days=rng.randint(*PAYMENT_DELAY_DAYS))
        if rng.random() < SPLIT_PAYMENT_SHARE and invoice.total > 1000:
            first = money(invoice.total * Decimal(str(round(rng.uniform(0.3, 0.7), 2))))
            parts = [
                (pay_date, first),
                (pay_date + timedelta(days=rng.randint(3, 20)), invoice.total - first),
            ]
        else:
            parts = [(pay_date, invoice.total)]
        ids = []
        for d, amount in parts:
            txn = BankTxn(
                id=f"TX{len(txns) + 1:06d}",
                date=d,
                amount=amount,
                reference=_reference(rng, invoice),
                counterparty=counterparty(invoice),
            )
            txns.append(txn)
            ids.append(txn.id)
        paid[invoice.id] = ids
    return txns, paid
