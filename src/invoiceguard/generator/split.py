"""Train/val/test/held-out splits, fixed once at generation time (PLAN_v1.md, Part F).

- Invoices with a held-out error type go to `heldout_type`, whoever the supplier is,
  so training never sees those error types.
- Invoices from test suppliers go to `test`, so training never sees those suppliers.
- The rest are split into train/val by invoice.
"""

import random

from invoiceguard.generator.corpus import Corpus

SPLITS = ("train", "val", "test", "heldout_type")


def assign_splits(
    rng: random.Random,
    corpus: Corpus,
    test_supplier_ids: set[str],
    heldout_codes: set[str],
    val_share: float,
) -> dict[str, str]:
    splits: dict[str, str] = {}
    for invoice_id, inv in corpus.invoices.items():
        codes = {e.code for e in corpus.labels.get(invoice_id, [])}
        if codes & heldout_codes:
            splits[invoice_id] = "heldout_type"
        elif inv.supplier_id in test_supplier_ids:
            splits[invoice_id] = "test"
        else:
            splits[invoice_id] = "val" if rng.random() < val_share else "train"
    return splits
