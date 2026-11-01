"""Build the whole synthetic dataset from one seed and write it to disk.

Output folder:
    manifest.json          seed, settings used, counts
    suppliers.json         supplier master data (with layout per supplier)
    buyers.json            the buyer's GST registrations
    layouts.json           layout specs (held-out ones marked)
    purchase_orders.json
    invoices.json          ground truth: what is printed on each invoice
    bank_txns.csv
    labels.json            per invoice: injected errors, split, true PO/payment, file info
    files/                 rendered invoices (text PDFs and noisy images)
"""

import csv
import json
import random
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

from faker import Faker

from invoiceguard.config import load_rate_table, load_settings, load_state_names
from invoiceguard.generator.bank import make_payments
from invoiceguard.generator.corpus import Corpus
from invoiceguard.generator.inject import Injector
from invoiceguard.generator.invoices import make_clean_documents
from invoiceguard.generator.layouts.render import render_invoice_pdf
from invoiceguard.generator.layouts.spec import make_layout_specs
from invoiceguard.generator.noise import pdf_to_noisy_image
from invoiceguard.generator.parties import make_buyer_branches, make_suppliers, pick_buyer
from invoiceguard.generator.split import assign_splits

GENERATOR_VERSION = "1"
N_LATE_START_SUPPLIERS = 4
LATE_START_DAYS = (120, 300)
N_PRICE_CREEP_SERIES = 2
N_NEW_SUPPLIER_LARGE = 2


def _dump_json(path: Path, data: Any) -> None:
    # LF everywhere so the same seed gives byte-identical files on Windows and Linux.
    text = json.dumps(data, indent=2, ensure_ascii=False, default=str)
    path.write_text(text, encoding="utf-8", newline="\n")


def generate_dataset(
    seed: int, out_dir: Path, n_invoices: int | None = None, render: bool = True
) -> dict[str, Any]:
    s = load_settings().generator
    n_invoices = n_invoices or s.n_invoices
    start: date = s.start_date
    end: date = s.end_date
    rng = random.Random(seed)
    fake = Faker("en_IN")
    fake.seed_instance(seed)
    rates = load_rate_table()
    state_names = load_state_names()

    # Parties, test suppliers and layouts
    buyers = make_buyer_branches(rng)
    suppliers = make_suppliers(rng, fake, s.n_suppliers, s.supplier_states)
    test_ids = set(rng.sample([sup.id for sup in suppliers], s.n_test_suppliers))
    layouts = make_layout_specs(rng, s.n_layouts, s.n_heldout_layouts)
    seen_layouts = [entry.id for entry in layouts if not entry.heldout]
    heldout_layouts = [entry.id for entry in layouts if entry.heldout]
    for i, sid in enumerate(sorted(test_ids)):
        supplier = next(sup for sup in suppliers if sup.id == sid)
        supplier.layout_id = (
            heldout_layouts[i] if i < len(heldout_layouts) else rng.choice(seen_layouts)
        )
    for supplier in suppliers:
        if supplier.id not in test_ids:
            supplier.layout_id = rng.choice(seen_layouts)
    late_starts = {
        sid: rng.randint(*LATE_START_DAYS)
        for sid in rng.sample([sup.id for sup in suppliers], N_LATE_START_SUPPLIERS)
    }

    # Clean documents
    invoices, pos, po_map = make_clean_documents(
        rng, suppliers, late_starts, buyers, pick_buyer, rates, n_invoices, start, end
    )
    corpus = Corpus(
        suppliers={sup.id: sup for sup in suppliers},
        buyers=buyers,
        invoices={inv.id: inv for inv in invoices},
        pos={po.id: po for po in pos},
        po_of_invoice=po_map,
        end_date=end,
    )

    # Errors, payments, bank-side errors
    injector = Injector(rng, corpus, rates, s.approval_limit, s.supplier_states)
    injector.price_creep(N_PRICE_CREEP_SERIES)
    injector.new_supplier_large(sorted(late_starts), N_NEW_SUPPLIER_LARGE)
    injector.run(s.error_rate, s.two_error_share, s.soft_share)
    ordered = sorted(corpus.invoices.values(), key=lambda inv: (inv.date, inv.id))
    txns, paid = make_payments(rng, ordered, s.payment_probability)
    corpus.txns = {t.id: t for t in txns}
    corpus.payments = paid
    injector.apply_bank_errors()

    splits = assign_splits(rng, corpus, test_ids, set(s.heldout_error_types), s.val_share)

    # File type and noise come from their own random stream, so rendering
    # on or off never changes the data itself.
    render_rng = random.Random(seed + 1)
    layout_by_id = {entry.id: entry for entry in layouts}
    files_dir = out_dir / "files"
    files_dir.mkdir(parents=True, exist_ok=True)
    noise_levels = list(s.noise_weights)
    noise_weights = list(s.noise_weights.values())

    labels: list[dict[str, Any]] = []
    for invoice_id in sorted(corpus.invoices):
        inv = corpus.invoices[invoice_id]
        supplier = corpus.suppliers[inv.supplier_id]
        is_pdf = render_rng.random() < s.pdf_share
        noise = None if is_pdf else render_rng.choices(noise_levels, noise_weights)[0]
        noise_seed = render_rng.randrange(2**32)
        file_name = f"{invoice_id}.pdf"
        if render:
            pdf_path = files_dir / file_name
            render_invoice_pdf(inv, layout_by_id[supplier.layout_id], state_names, pdf_path)
            if not is_pdf:
                image_path = pdf_to_noisy_image(
                    pdf_path, files_dir / invoice_id, noise or "clean", random.Random(noise_seed)
                )
                pdf_path.unlink()
                file_name = image_path.name
        elif not is_pdf:
            file_name = f"{invoice_id}.{'png' if noise == 'clean' else 'jpg'}"
        errors = corpus.labels.get(invoice_id, [])
        labels.append(
            {
                "invoice_id": invoice_id,
                "supplier_id": inv.supplier_id,
                "split": splits[invoice_id],
                "errors": [e.model_dump() for e in errors],
                "true_po_id": corpus.po_of_invoice[invoice_id],
                "true_payment_txn_ids": corpus.payments.get(invoice_id, []),
                "layout_id": supplier.layout_id,
                "layout_heldout": layout_by_id[supplier.layout_id].heldout,
                "file": f"files/{file_name}",
                "file_type": "pdf_text" if is_pdf else "image",
                "noise": noise,
            }
        )

    # Write everything
    _dump_json(out_dir / "suppliers.json", [sup.model_dump(mode="json") for sup in suppliers])
    _dump_json(out_dir / "buyers.json", [b.model_dump(mode="json") for b in buyers])
    _dump_json(out_dir / "layouts.json", [entry.model_dump(mode="json") for entry in layouts])
    _dump_json(
        out_dir / "purchase_orders.json", [po.model_dump(mode="json") for po in corpus.pos.values()]
    )
    _dump_json(
        out_dir / "invoices.json",
        [corpus.invoices[i].model_dump(mode="json") for i in sorted(corpus.invoices)],
    )
    _dump_json(out_dir / "labels.json", labels)
    with (out_dir / "bank_txns.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f, fieldnames=["id", "date", "amount", "reference", "counterparty"], lineterminator="\n"
        )
        writer.writeheader()
        for txn in sorted(corpus.txns.values(), key=lambda t: (t.date, t.id)):
            writer.writerow(txn.model_dump(mode="json"))

    summary = {
        "generator_version": GENERATOR_VERSION,
        "seed": seed,
        "as_of_date": end.isoformat(),  # "today" for date rules: future = after this date
        "rates_unverified": bool(rates.unverified_codes()),
        "settings": s.model_dump(mode="json"),
        "counts": {
            "suppliers": len(suppliers),
            "test_suppliers": len(test_ids),
            "layouts": len(layouts),
            "heldout_layouts": len(heldout_layouts),
            "invoices": len(corpus.invoices),
            "purchase_orders": len(corpus.pos),
            "bank_txns": len(corpus.txns),
            "invoices_with_errors": sum(1 for entry in labels if entry["errors"]),
            "by_split": dict(Counter(entry["split"] for entry in labels)),
            "by_error": dict(Counter(e["code"] for entry in labels for e in entry["errors"])),
            "by_kind": dict(Counter(e["kind"] for entry in labels for e in entry["errors"])),
            "by_file_type": dict(Counter(entry["file_type"] for entry in labels)),
        },
    }
    _dump_json(out_dir / "manifest.json", summary)
    return summary
