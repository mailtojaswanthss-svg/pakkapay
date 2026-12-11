"""Read and write the dataset as plain CSV files, one table per file.

Layout of a generated dataset:

    <root>/manifest.json            seed, counts, file hashes
    <root>/buyer.json
    <root>/vendors.csv
    <root>/batch_<n>/batch.json     period, run date, held out or not
    <root>/batch_<n>/purchase_register.csv
    <root>/batch_<n>/gstr2b.csv
    <root>/batch_<n>/filings.csv
    <root>/batch_<n>/prior_payouts.csv
    <root>/truth/batch_<n>_labels.csv        right answers (evaluation only)
    <root>/truth/batch_<n>_gstr2b_only.csv

`load_batch` reads everything an agent may see. It never touches `truth/`.
"""

import csv
import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, get_origin

from pydantic import BaseModel

from invoiceguard.domain import (
    BatchInfo,
    Buyer,
    Gstr2bRow,
    PriorPayout,
    PurchaseInvoice,
    SupplierFiling,
    Vendor,
)

LIST_SEPARATOR = ";"


def _is_tuple_field(model: type[BaseModel], name: str) -> bool:
    return get_origin(model.model_fields[name].annotation) is tuple


def columns(model: type[BaseModel]) -> list[str]:
    """Identifiers and dates first, money (`*_paise`) last, the total at the very end."""
    names = list(model.model_fields)
    money = [n for n in names if n.endswith("_paise") and n != "total_paise"]
    total = [n for n in names if n == "total_paise"]
    return [n for n in names if n not in money and n not in total] + money + total


def write_csv(path: Path, model: type[BaseModel], records: Sequence[BaseModel]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns(model), lineterminator="\n")
        writer.writeheader()
        for record in records:
            row = record.model_dump(mode="json")
            writer.writerow(
                {
                    key: LIST_SEPARATOR.join(value)
                    if isinstance(value, list)
                    else ("" if value is None else value)
                    for key, value in row.items()
                }
            )


def read_csv[M: BaseModel](path: Path, model: type[M]) -> list[M]:
    records = []
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            data: dict[str, Any] = {}
            for key, value in row.items():
                if _is_tuple_field(model, key):
                    data[key] = tuple(value.split(LIST_SEPARATOR)) if value else ()
                else:
                    data[key] = None if value == "" else value
            records.append(model.model_validate(data))
    return records


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False, default=str)
    path.write_text(text + "\n", encoding="utf-8", newline="\n")


def batch_dir(root: Path, batch: int) -> Path:
    return root / f"batch_{batch}"


def truth_path(root: Path, batch: int, name: str) -> Path:
    return root / "truth" / f"batch_{batch}_{name}.csv"


@dataclass(frozen=True)
class BatchData:
    """Everything the agent is allowed to see for one batch."""

    info: BatchInfo
    buyer: Buyer
    vendors: list[Vendor]
    register: list[PurchaseInvoice]
    gstr2b: list[Gstr2bRow]
    filings: list[SupplierFiling]
    prior_payouts: list[PriorPayout]


def write_batch(root: Path, data: BatchData) -> None:
    folder = batch_dir(root, data.info.batch)
    write_json(folder / "batch.json", data.info.model_dump(mode="json"))
    write_csv(folder / "purchase_register.csv", PurchaseInvoice, data.register)
    write_csv(folder / "gstr2b.csv", Gstr2bRow, data.gstr2b)
    write_csv(folder / "filings.csv", SupplierFiling, data.filings)
    write_csv(folder / "prior_payouts.csv", PriorPayout, data.prior_payouts)


def load_batch(root: Path, batch: int) -> BatchData:
    folder = batch_dir(root, batch)
    info = BatchInfo.model_validate_json((folder / "batch.json").read_text(encoding="utf-8"))
    buyer = Buyer.model_validate_json((root / "buyer.json").read_text(encoding="utf-8"))
    return BatchData(
        info=info,
        buyer=buyer,
        vendors=read_csv(root / "vendors.csv", Vendor),
        register=read_csv(folder / "purchase_register.csv", PurchaseInvoice),
        gstr2b=read_csv(folder / "gstr2b.csv", Gstr2bRow),
        filings=read_csv(folder / "filings.csv", SupplierFiling),
        prior_payouts=read_csv(folder / "prior_payouts.csv", PriorPayout),
    )
