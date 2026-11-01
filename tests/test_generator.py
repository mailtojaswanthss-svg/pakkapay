import json
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import pytest

from invoiceguard.config import load_rate_table, load_settings, load_state_codes
from invoiceguard.db.load import load_dataset
from invoiceguard.db.session import init_db, make_engine, make_session_factory
from invoiceguard.domain import Invoice, PurchaseOrder, money
from invoiceguard.generator.dataset import generate_dataset
from invoiceguard.generator.inject import HARD_CODES, SOFT_CODES
from invoiceguard.rules.gstin import validate_gstin

N_INVOICES = 600
STATE_CODES = load_state_codes()
RATES = load_rate_table()
SETTINGS = load_settings().generator


def _read(folder: Path, name: str) -> Any:
    return json.loads((folder / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def dataset(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    folder = tmp_path_factory.mktemp("synthetic")
    generate_dataset(seed=7, out_dir=folder, n_invoices=N_INVOICES, render=False)
    invoices = {i["id"]: Invoice.model_validate(i) for i in _read(folder, "invoices.json")}
    pos = {p["id"]: PurchaseOrder.model_validate(p) for p in _read(folder, "purchase_orders.json")}
    labels = {entry["invoice_id"]: entry for entry in _read(folder, "labels.json")}
    txns = {}
    for line in (folder / "bank_txns.csv").read_text(encoding="utf-8").splitlines()[1:]:
        tid, d, amount, *_ = line.split(",")
        txns[tid] = {"date": d, "amount": Decimal(amount), "raw": line}
    return {
        "folder": folder,
        "invoices": invoices,
        "pos": pos,
        "labels": labels,
        "txns": txns,
        "suppliers": {s["id"]: s for s in _read(folder, "suppliers.json")},
        "layouts": {entry["id"]: entry for entry in _read(folder, "layouts.json")},
    }


def arithmetic_problems(inv: Invoice) -> list[str]:
    """Independent re-check of what a clean invoice must satisfy (week 3 turns this into rules)."""
    problems = []
    for line in inv.lines:
        if line.amount != money(line.quantity * line.unit_price):
            problems.append("line_amount")
        if line.hsn_sac is None:
            problems.append("hsn_missing")
        elif line.tax_rate != RATES.rate_for(line.hsn_sac, inv.date):
            problems.append("rate")
    if inv.subtotal != money(sum((entry.amount for entry in inv.lines), Decimal(0))):
        problems.append("subtotal")
    tax = sum((entry.amount * entry.tax_rate / 100 for entry in inv.lines), Decimal(0))
    intra = inv.supplier.state_code == (inv.place_of_supply or inv.buyer.state_code)
    if intra and not (
        inv.igst == 0 and inv.cgst == inv.sgst and abs(inv.cgst + inv.sgst - tax) <= 1
    ):
        problems.append("split")
    if not intra and not (inv.cgst == 0 and inv.sgst == 0 and abs(inv.igst - tax) <= 1):
        problems.append("split")
    gross = inv.subtotal + inv.cgst + inv.sgst + inv.igst
    if inv.total != gross.quantize(Decimal(1), rounding=ROUND_HALF_UP) or abs(
        inv.round_off
    ) > Decimal("0.5"):
        problems.append("total")
    if not validate_gstin(inv.supplier.gstin or "", STATE_CODES).valid:
        problems.append("gstin")
    return problems


def codes_of(label: dict[str, Any]) -> set[str]:
    return {e["code"] for e in label["errors"]}


def test_same_seed_gives_identical_data(tmp_path: Path) -> None:
    for name in ("a", "b"):
        generate_dataset(seed=11, out_dir=tmp_path / name, n_invoices=200, render=False)
    for file in ("invoices.json", "labels.json", "purchase_orders.json", "bank_txns.csv"):
        assert (tmp_path / "a" / file).read_bytes() == (tmp_path / "b" / file).read_bytes(), file


def test_clean_invoices_have_no_problems(dataset: dict[str, Any]) -> None:
    clean = [
        inv
        for inv_id, inv in dataset["invoices"].items()
        if not dataset["labels"][inv_id]["errors"]
    ]
    assert len(clean) > N_INVOICES * 0.6
    bad = {inv.id: arithmetic_problems(inv) for inv in clean if arithmetic_problems(inv)}
    assert not bad


def test_soft_patterns_pass_the_rules(dataset: dict[str, Any]) -> None:
    soft_only = [
        dataset["invoices"][i]
        for i, entry in dataset["labels"].items()
        if entry["errors"] and all(e["kind"] == "soft" for e in entry["errors"])
    ]
    assert soft_only
    assert not {inv.id: arithmetic_problems(inv) for inv in soft_only if arithmetic_problems(inv)}


def test_error_rate_and_coverage(dataset: dict[str, Any]) -> None:
    labels = dataset["labels"].values()
    share = sum(1 for entry in labels if entry["errors"]) / len(dataset["labels"])
    assert 0.12 < share < 0.35
    seen = Counter(e["code"] for entry in labels for e in entry["errors"])
    assert set(HARD_CODES) <= set(seen)
    assert set(SOFT_CODES) <= set(seen)


@pytest.mark.parametrize("code", HARD_CODES)
def test_each_hard_error_is_really_present(dataset: dict[str, Any], code: str) -> None:
    invoices, labels, pos, txns = (
        dataset["invoices"],
        dataset["labels"],
        dataset["pos"],
        dataset["txns"],
    )
    end = SETTINGS.end_date
    po_numbers = {p.number for p in pos.values()}
    targets = [i for i, entry in labels.items() if code in codes_of(entry)]
    assert targets
    for inv_id in targets:
        inv = invoices[inv_id]
        label = labels[inv_id]
        variant = next(e["variant"] for e in label["errors"] if e["code"] == code)
        po = pos[label["true_po_id"]]
        paid = [txns[t] for t in label["true_payment_txn_ids"]]
        problems = arithmetic_problems(inv)
        if code == "GSTIN_INVALID":
            assert "gstin" in problems
        elif code == "TAX_SPLIT_WRONG":
            assert "split" in problems
        elif code == "TAX_RATE_MISMATCH":
            assert "rate" in problems
        elif code == "TOTAL_MISMATCH":
            assert {"line_amount", "total"} & set(problems)
        elif code == "FIELD_MISSING":
            assert (
                inv.buyer.gstin is None or inv.place_of_supply is None or "hsn_missing" in problems
            )
        elif code == "DUPLICATE":
            others = [
                o
                for o in invoices.values()
                if o.id != inv.id
                and o.supplier_id == inv.supplier_id
                and (
                    o.number == inv.number
                    or [entry.amount for entry in o.lines] == [entry.amount for entry in inv.lines]
                )
            ]
            assert others
        elif code == "PO_MISMATCH":
            po_pairs = {(entry.hsn_sac, entry.quantity, entry.unit_price) for entry in po.lines}
            inv_pairs = {(entry.hsn_sac, entry.quantity, entry.unit_price) for entry in inv.lines}
            assert inv.po_number not in po_numbers or not inv_pairs <= po_pairs
        elif code == "PRICE_ANOMALY":
            assert "x" in variant
        elif code == "PLACE_OF_SUPPLY_SUSPECT":
            assert inv.place_of_supply != inv.buyer.state_code
        elif code == "DATE_SUSPECT":
            after_payment = any(p["date"] < inv.date.isoformat() for p in paid)
            assert inv.date > end or inv.date > po.valid_until or after_payment
        elif code == "PAYMENT_MISMATCH":
            wrong_amount = sum(p["amount"] for p in paid) != inv.total
            wrong_ref = all(inv.number not in p["raw"] for p in paid)
            assert paid and (wrong_amount or wrong_ref)


def test_splits_do_not_leak(dataset: dict[str, Any]) -> None:
    heldout = set(SETTINGS.heldout_error_types)
    by_split: dict[str, set[str]] = {}
    for label in dataset["labels"].values():
        by_split.setdefault(label["split"], set()).add(label["supplier_id"])
        if label["split"] != "heldout_type":
            assert not codes_of(label) & heldout
    assert not by_split["test"] & (by_split["train"] | by_split["val"])


def test_unlabelled_invoices_match_their_po_exactly(dataset: dict[str, Any]) -> None:
    """Catches injectors that change an invoice but forget to label it."""
    for inv_id, label in dataset["labels"].items():
        if label["errors"]:
            continue
        inv = dataset["invoices"][inv_id]
        po = dataset["pos"][label["true_po_id"]]
        assert inv.po_number == po.number, inv_id
        invoiced = sorted((l.hsn_sac, l.quantity, l.unit_price) for l in inv.lines)  # noqa: E741
        ordered = sorted((l.hsn_sac, l.quantity, l.unit_price) for l in po.lines)  # noqa: E741
        assert invoiced == ordered, inv_id


def test_buyer_branch_addresses_match_their_city(dataset: dict[str, Any]) -> None:
    buyers = _read(dataset["folder"], "buyers.json")
    assert [b["state_code"] for b in buyers] == ["33", "29"]
    assert "Chennai" in buyers[0]["address"]
    assert "Bengaluru" in buyers[1]["address"]


def test_manifest_records_the_as_of_date(dataset: dict[str, Any]) -> None:
    manifest = _read(dataset["folder"], "manifest.json")
    assert manifest["as_of_date"] == SETTINGS.end_date.isoformat()


def test_heldout_layouts_only_for_test_suppliers(dataset: dict[str, Any]) -> None:
    test_suppliers = {
        entry["supplier_id"] for entry in dataset["labels"].values() if entry["split"] == "test"
    }
    for supplier in dataset["suppliers"].values():
        if dataset["layouts"][supplier["layout_id"]]["heldout"]:
            assert supplier["id"] in test_suppliers


def test_invoice_numbers(dataset: dict[str, Any]) -> None:
    max_len = load_settings().rules.invoice_number_max_length
    seen: Counter[tuple[str, str]] = Counter()
    for inv in dataset["invoices"].values():
        assert len(inv.number) <= max_len
        seen[(inv.supplier_id, inv.number)] += 1
    repeated = {key for key, n in seen.items() if n > 1}
    resent = {
        (dataset["invoices"][i].supplier_id, dataset["invoices"][i].number)
        for i, entry in dataset["labels"].items()
        if any(e["variant"] == "resend_same_number" for e in entry["errors"])
    }
    assert repeated <= resent


def test_dataset_loads_into_db(dataset: dict[str, Any]) -> None:
    engine = make_engine("sqlite://")
    init_db(engine)
    with make_session_factory(engine)() as session:
        counts = load_dataset(session, dataset["folder"])
    assert counts["invoices"] == len(dataset["invoices"])


@pytest.mark.slow
def test_rendering_writes_pdfs_and_images(tmp_path: Path) -> None:
    generate_dataset(seed=3, out_dir=tmp_path, n_invoices=12, render=True)
    labels = _read(tmp_path, "labels.json")
    for label in labels:
        assert (tmp_path / label["file"]).stat().st_size > 1000
    assert {entry["file_type"] for entry in labels} == {"pdf_text", "image"}


@pytest.mark.slow
def test_rendered_pdfs_print_every_value_in_full(tmp_path: Path) -> None:
    """The printed invoice must match the ground truth: no cut-off text (a real bug once)."""
    import pdfplumber

    from invoiceguard.generator.layouts.render import format_amount

    generate_dataset(seed=5, out_dir=tmp_path, n_invoices=60, render=True)
    invoices = {i["id"]: Invoice.model_validate(i) for i in _read(tmp_path, "invoices.json")}
    pdfs = [entry for entry in _read(tmp_path, "labels.json") if entry["file"].endswith(".pdf")]
    assert pdfs
    for entry in pdfs:
        with pdfplumber.open(tmp_path / entry["file"]) as pdf:
            text = " ".join((pdf.pages[0].extract_text() or "").split())
        inv = invoices[entry["invoice_id"]]
        for line in inv.lines:
            assert line.description in text, (entry["invoice_id"], line.description)
            assert any(format_amount(line.amount, grouping) in text for grouping in (True, False))
            assert any(
                format_amount(line.unit_price, grouping) in text for grouping in (True, False)
            )


def test_rules_round_trip_on_generated_data(dataset: dict[str, Any]) -> None:
    """Clean and soft-pattern invoices raise nothing; each week-3 error raises its code."""
    from invoiceguard.evaluation.rules import in_week3_scope
    from invoiceguard.rules.engine import default_context, run_rules
    from invoiceguard.rules.types import RuleInvoice

    ctx = default_context(SETTINGS.end_date)
    missed, false_alarms = [], []
    for inv in sorted(dataset["invoices"].values(), key=lambda i: (i.date, i.id)):
        found = {
            f.code for f in run_rules(RuleInvoice.from_domain(inv), ctx) if f.severity != "info"
        }
        errors = dataset["labels"][inv.id]["errors"]
        labelled = {e["code"] for e in errors}
        missed += [
            (inv.id, e["code"], e["variant"])
            for e in errors
            if in_week3_scope(e["code"], e["variant"]) and e["code"] not in found
        ]
        false_alarms += [(inv.id, code) for code in found - labelled]
    assert not missed
    assert not false_alarms
