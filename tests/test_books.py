"""A business's own files: read exactly, asked about when unclear, never guessed or leaked."""

import csv
import json
import os
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from builders import OTHER_VALID_GSTIN, V_IN, V_OUT
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st
from typer.testing import CliRunner

from invoiceguard import guards
from invoiceguard.api import create_app
from invoiceguard.auth import Role, add_user
from invoiceguard.books import load, values
from invoiceguard.books.answers import NeedsAnswers
from invoiceguard.books.gstr2b import BadFile
from invoiceguard.cli import app
from invoiceguard.config import load_rate_table, load_settings
from invoiceguard.data_gen.files import BatchData, load_batch
from invoiceguard.data_gen.generate import generate_dataset
from invoiceguard.db.audit import write_atomically
from invoiceguard.db.migrate import upgrade_to_head
from invoiceguard.db.session import make_engine, make_session_factory
from invoiceguard.domain import Action, DocType, InvoiceStatus, normalise_invoice_number
from invoiceguard.evaluation.arms import rules_only
from invoiceguard.evaluation.run import with_policy
from invoiceguard.followup import run_follow_up
from invoiceguard.matcher import match_batch
from invoiceguard.policy import Decision, Rules
from invoiceguard.rules.gstin import make_gstin

CFG = load_settings()
AS_OF = date(2026, 5, 25)
BUYER = make_gstin("33", "AAACB1111K")
HEADER = "Supplier GSTIN,Supplier name,Invoice no,Invoice date,Taxable value,CGST,SGST,IGST,Total"
LOCAL = f'{V_IN.gstin},Local Traders,INV-1,10-04-2026,"10,000.00",900,900,,"₹11,800.00"'
FAR = f"{V_OUT.gstin},Far Mills,FM/7,11/04/2026,5000,,,900.00,5900"
runner = CliRunner()


def bill(number: str = "INV-1", **changes: Any) -> dict[str, Any]:
    base = {"inum": number, "dt": "10-04-2026", "pos": "33", "rev": "N", "itcavl": "Y"}
    amounts = {"txval": 10000.0, "cgst": 900.0, "sgst": 900.0, "igst": 0}
    return base | {"items": [{"num": 1, "rt": 18, **amounts}]} | changes


def note(number: str = "CN-1", kind: str = "C") -> dict[str, Any]:
    made = bill() | {"ntnum": number, "typ": kind}
    del made["inum"]
    return made


def far_bill(**changes: Any) -> dict[str, Any]:
    flat = {"txval": 5000, "igst": 900, "cgst": 0, "sgst": 0}
    made = bill("FM/7", dt="11-04-2026", **flat) | changes
    del made["items"]
    return made


def portal(period: str = "042026", gstin: str = BUYER, **sections: Any) -> dict[str, Any]:
    if not sections:
        sections = {"b2b": [from_(V_IN.gstin, bill()), from_(V_OUT.gstin, far_bill())]}
    return {"data": {"gstin": gstin, "rtnprd": period, "docdata": sections}}


def from_(gstin: str, *docs: dict[str, Any], key: str = "inv") -> dict[str, Any]:
    return {"ctin": gstin, "trdnm": "A supplier", "supfildt": "11-05-2026", key: list(docs)}


class Books:
    """One business's folder and files, and the person who answers the questions."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.root = folder / "books"
        self.write(LOCAL, FAR)
        self.portal(portal())

    def write(self, *lines: str, header: str = HEADER, encoding: str = "utf-8") -> None:
        (self.folder / "p.csv").write_bytes("\r\n".join([header, *lines]).encode(encoding))

    def portal(self, *parts: Any) -> None:
        self.parts = []
        for n, part in enumerate(parts):
            path = self.folder / f"2b_{n}.json"
            path.write_text(part if isinstance(part, str) else json.dumps(part), encoding="utf-8")
            self.parts.append(path)

    def paid(self, *lines: str) -> Path:
        path = self.folder / "paid.csv"
        path.write_text("\n".join(["GSTIN,Invoice no,Amount,Paid on", *lines]), encoding="utf-8")
        return path

    def prepare(self, paid: Path | None = None, as_of: date = AS_OF) -> load.Prepared:
        return load.prepare(
            self.root,
            name="My Shop",
            purchases_file=self.folder / "p.csv",
            gstr2b_files=self.parts,
            payments_file=paid,
            as_of=as_of,
            heldout_batch=CFG.data_gen.heldout_batch,
        )

    def answer(self, name: str, given: dict[str, str] | str) -> None:
        """Fill in the last column, as a person would in Excel."""
        path = self.root / "answers" / name
        with path.open(encoding="utf-8-sig", newline="") as f:
            header, *lines = csv.reader(f)
        for line in lines:
            line[-1] = given if isinstance(given, str) else given.get(line[0], "")
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            csv.writer(f).writerows([header, *lines])

    def ready(self, filed: dict[str, str] | str = "20-05-2026", **kw: Any) -> load.Prepared:
        with pytest.raises(NeedsAnswers):
            self.prepare(**kw)
        self.answer("suppliers.csv", filed)
        return self.prepare(**kw)

    def check(self, ready: load.Prepared) -> dict[str, Decision]:
        url = upgrade_to_head(f"sqlite:///{(self.root / 'pakkapay.db').as_posix()}")
        done = load.save_and_check(self.root, ready, make_session_factory(make_engine(url)), CFG)
        assert done.chain.ok and not done.run.bound_violations
        numbers = {i.invoice_id: i.invoice_number for i in ready.data.register}
        return {numbers[d.invoice_id]: d for d in done.run.decisions}


@pytest.fixture
def books(tmp_path: Path) -> Books:
    return Books(tmp_path)


# --- the whole way through ---


def test_own_files_are_checked_and_only_unsafe_gst_is_held(books: Books) -> None:
    ready = books.ready({V_IN.gstin: "20-05-2026", V_OUT.gstin: "Not filed"})
    done = books.check(ready)
    assert done["INV-1"].action is Action.RELEASE_FULL
    assert done["INV-1"].release_paise == 11_800_00
    assert done["FM/7"].status is InvoiceStatus.SUPPLIER_3B_NOT_FILED
    assert (done["FM/7"].release_paise, done["FM/7"].hold_paise) == (5_000_00, 900_00)
    assert load_batch(books.root, 1) == ready.data


def test_imported_files_get_the_same_decisions_as_the_made_up_batch_they_came_from(
    books: Books, tmp_path: Path
) -> None:
    """Write batch 1 the way a portal and a business would, and read it back."""
    generate_dataset(CFG.data_gen, load_rate_table(), tmp_path / "made")
    data = load_batch(tmp_path / "made", 1)
    _export(books, data)
    with pytest.raises(NeedsAnswers):
        books.prepare(_paid(books, data))
    filed = {f.supplier_gstin: f.gstr3b_filed_on for f in data.filings}
    books.answer(
        "suppliers.csv", {g: f"{d:%d-%m-%Y}" if d else "not filed" for g, d in filed.items()}
    )
    originals = {
        (r.supplier_gstin, r.invoice_number): r.original_invoice_number or ""
        for r in data.gstr2b
        if r.doc_type is DocType.CREDIT_NOTE
    }
    path = books.root / "answers" / "credit_notes.csv"
    with path.open(encoding="utf-8-sig", newline="") as f:
        header, *lines = csv.reader(f)
    with path.open("w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerows([header, *([*x[:-1], originals[x[0], x[2]]] for x in lines)])

    ready = books.prepare(_paid(books, data))
    got = _by_position(ready.data)
    want = _by_position(data)
    assert len(ready.data.register) + len(ready.left_out) == len(data.register) == 200
    assert all("credit note" in x.reason for x in ready.left_out)
    # The only allowed difference: real books have no separate supplier list, so a GSTIN that
    # belongs to someone else can't be told from a new supplier. It must still not be paid in full.
    different = {k for k in got if got[k] != want[k]}
    assert all(want[k][0] is InvoiceStatus.WRONG_GSTIN for k in different)
    assert all(got[k][1] is not Action.RELEASE_FULL for k in different)


def _by_position(data: BatchData) -> dict[tuple[str, str, date, int], Any]:
    match = match_batch(data, CFG.matcher, load.load_state_codes())
    run = with_policy(rules_only(data, match, CFG), data, Rules.from_settings(CFG))
    done = {d.invoice_id: d for d in run.decisions}
    seen: dict[tuple[str, str, date, int], Any] = {}
    for i in sorted(data.register, key=lambda x: x.invoice_id):
        key = (i.supplier_gstin, normalise_invoice_number(i.invoice_number), i.invoice_date, 0)
        while key in seen:
            key = (*key[:3], key[3] + 1)
        d = done[i.invoice_id]
        seen[key] = (d.status, d.action, d.release_paise, d.hold_paise)
    return seen


def _rupees(paise: int) -> str:
    return f"{Decimal(paise) / 100:.2f}"


def _export(books: Books, data: BatchData) -> None:
    names = {v.vendor_id: v.name for v in data.vendors}
    books.write(
        *(
            f'{i.supplier_gstin},"{names[i.vendor_id]}",{i.invoice_number},{i.invoice_date:%d-%m-%Y},'
            + ",".join(
                _rupees(p)
                for p in (i.taxable_paise, i.cgst_paise, i.sgst_paise, i.igst_paise, i.total_paise)
            )
            for i in sorted(data.register, key=lambda x: x.invoice_id)
        )
    )
    sections: dict[str, Any] = {"b2b": [], "cdnr": []}
    for r in data.gstr2b:
        is_note = r.doc_type is DocType.CREDIT_NOTE
        doc = {
            "ntnum" if is_note else "inum": r.invoice_number,
            "typ": "C" if is_note else "R",
            "dt": f"{r.invoice_date:%d-%m-%Y}",
            "pos": r.place_of_supply,
            "txval": r.taxable_paise / 100,
            "cgst": r.cgst_paise / 100,
            "sgst": r.sgst_paise / 100,
            "igst": r.igst_paise / 100,
        }
        entry = from_(r.supplier_gstin, doc, key="nt" if is_note else "inv")
        sections["cdnr" if is_note else "b2b"].append(entry)
    books.portal(portal(gstin=data.buyer.gstin, **sections))


def _paid(books: Books, data: BatchData) -> Path:
    gstins = {v.vendor_id: v.gstin for v in data.vendors}
    return books.paid(
        *(
            f"{gstins[p.vendor_id]},{p.invoice_number},{_rupees(p.amount_paise)},{p.paid_on}"
            for p in data.prior_payouts
        )
    )


# --- questions GSTR-2B leaves open ---


def test_nothing_is_assumed_about_gstr3b(books: Books) -> None:
    with pytest.raises(NeedsAnswers) as ask:
        books.prepare()
    assert [p.name for p in ask.value.paths] == ["suppliers.csv"]
    books.answer("suppliers.csv", {V_IN.gstin: "20-05-2026"})  # one left blank
    with pytest.raises(NeedsAnswers):
        books.prepare()
    kept = (books.root / "answers" / "suppliers.csv").read_text(encoding="utf-8-sig")
    assert "20-05-2026" in kept  # the answer already given is not lost
    assert not list(books.root.glob("batch_*"))


@pytest.mark.parametrize("bad", ["yes", "31-02-2026", "26-05-2026"])
def test_an_unusable_gstr3b_answer_is_refused(books: Books, bad: str) -> None:
    with pytest.raises(BadFile, match=r"suppliers\.csv line 2"):
        books.ready(bad)


def test_an_answer_for_another_month_is_not_reused(books: Books) -> None:
    books.ready()
    books.portal(portal("032026"))
    with pytest.raises(NeedsAnswers):
        books.prepare()


def test_a_credit_note_sends_its_invoice_to_a_person(books: Books) -> None:
    sections = portal()["data"]["docdata"]
    books.portal(portal(**sections, cdnr=[from_(V_IN.gstin, note(), key="nt")]))
    with pytest.raises(NeedsAnswers):
        books.ready()
    books.answer("credit_notes.csv", "INV-99")
    with pytest.raises(BadFile, match="no invoice INV-99"):
        books.prepare()
    books.answer("credit_notes.csv", "inv 01")  # the same number, written differently
    ready = books.prepare()
    assert [(x.purchase.number, x.reason) for x in ready.left_out] == [
        ("INV-1", "credit note CN-1 reduces it")
    ]
    books.answer("credit_notes.csv", "none")
    assert not books.prepare().left_out


# --- what the rules must not settle ---


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"itcavl": "N"}, "credit is not available"),
        ({"rev": "Y"}, "reverse charge"),
        ({"cess": 10}, "cess"),
    ],
)
def test_unusual_invoices_are_left_for_a_person(
    books: Books, changes: dict[str, Any], reason: str
) -> None:
    books.portal(portal(b2b=[from_(V_IN.gstin, bill()), from_(V_OUT.gstin, far_bill(**changes))]))
    ready = books.ready()
    assert [x.purchase.number for x in ready.left_out] == ["FM/7"]
    assert reason in ready.left_out[0].reason
    assert "FM/7" not in books.check(ready)
    assert reason in (books.root / "batch_1" / "left_out.csv").read_text(encoding="utf-8-sig")


def test_an_amended_invoice_is_left_for_a_person_under_either_number(books: Books) -> None:
    amended = from_(V_OUT.gstin, far_bill(inum="FM/8", oinum="FM/7", oidt="11-04-2026"))
    books.portal(portal(b2b=[from_(V_IN.gstin, bill())], b2ba=[amended]))
    ready = books.ready()
    assert [x.reason for x in ready.left_out] == ["the supplier amended this document"]


def test_a_supplier_without_a_gstin_is_left_for_a_person(books: Books) -> None:
    books.write(LOCAL, ",Tea stall,T-1,10-04-2026,100,0,0,0,100")
    with pytest.raises(NeedsAnswers):
        books.prepare()
    books.answer("suppliers.csv", "20-05-2026")
    assert "no supplier GSTIN" in books.prepare().left_out[0].reason


def test_loading_the_same_invoice_twice_never_queues_it_twice(books: Books) -> None:
    books.check(books.ready())
    with pytest.raises(BadFile, match="already checked in batch 1"):
        books.prepare()
    extra = f"{V_IN.gstin},Local Traders,INV-2,12-04-2026,100,9,9,0,118"
    books.write(LOCAL, FAR, extra)
    ready = books.prepare()
    assert ready.data.info.batch == 2
    assert [i.invoice_number for i in ready.data.register] == ["INV-2"]
    assert ready.data.register[0].vendor_id == "S0001"  # the supplier keeps its id
    books.check(ready)
    books.write(LOCAL.replace("INV-1", "INV-3"))
    assert books.prepare().data.info.batch == 4  # 3 is reserved for the final test


def test_a_past_payment_and_a_double_booking_are_blocked(books: Books) -> None:
    books.write(LOCAL, FAR, FAR)
    paid = books.paid(f"{V_IN.gstin},INV 1,11800,02-05-2026", f"{OTHER_VALID_GSTIN},X,5,02-05-2026")
    ready = books.ready(paid=paid)
    assert ready.ignored_payments == 1
    done = books.check(ready)
    assert done["INV-1"].action is Action.BLOCK
    assert done["FM/7"].action is Action.BLOCK  # the second booking


def test_a_failed_check_leaves_no_half_made_batch(
    books: Books, monkeypatch: pytest.MonkeyPatch
) -> None:
    ready = books.ready()

    def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError("disk full")

    with monkeypatch.context() as m:
        m.setattr(load, "run_batch", fail)
        with pytest.raises(RuntimeError, match="disk full"):
            books.check(ready)
    assert not (books.root / "batch_1").exists()
    books.check(books.prepare())


# --- broken and awkward files ---


@pytest.mark.parametrize(
    ("line", "message"),
    [
        (LOCAL.replace("10-04-2026", "04/13/2026"), "is not a date"),
        (LOCAL.replace("900,900", "-900,900"), "is not an amount"),
        (LOCAL.replace("900,900", "NaN,900"), "is not an amount"),
        (LOCAL.replace("900,900", "900.001,900"), "two decimal places"),
        (LOCAL.replace("900,900", "800,900"), "not taxable value"),
        (LOCAL.replace("INV-1", "1.23E+11"), "Excel shortened"),
        (LOCAL.replace("INV-1", "--"), "document number is empty"),
        (LOCAL.replace('"10,000.00"', "10,000.00"), "comma outside quotes"),
        (LOCAL.replace("10-04-2026", "10-06-2026"), "is after 25-05-2026"),
    ],
)
def test_a_bad_line_stops_everything_and_names_the_line(
    books: Books, line: str, message: str
) -> None:
    books.write(FAR, line)
    with pytest.raises(BadFile, match="line 3") as err:
        books.prepare()
    assert message in str(err.value)
    assert not books.root.exists()


def test_every_bad_line_is_listed_at_once(books: Books) -> None:
    books.write(LOCAL.replace("INV-1", ""), FAR.replace("5000", "abc"))
    with pytest.raises(BadFile, match=r"(?s)line 2.*line 3"):
        books.prepare()


def test_one_invoice_split_over_two_lines_is_not_taken_as_two(books: Books) -> None:
    books.write(
        LOCAL,
        LOCAL.replace("10,000.00", "5,000.00")
        .replace("900,900", "450,450")
        .replace("11,800", "5,900"),
    )
    with pytest.raises(BadFile, match="lines 2 and 3 are both invoice INV-1"):
        books.prepare()


def test_columns_must_be_clear(books: Books) -> None:
    books.write(LOCAL, header=HEADER.replace("Total", "Something"))
    with pytest.raises(BadFile, match="no column for total"):
        books.prepare()
    books.write(LOCAL, header=f"{HEADER},Total amount")
    with pytest.raises(BadFile, match="more than one column could be the total"):
        books.prepare()


def test_excel_files_are_named_as_such(books: Books) -> None:
    (books.folder / "p.csv").write_bytes(b"PK\x03\x04rest of a workbook")
    with pytest.raises(BadFile, match="Excel workbook"):
        books.prepare()


def test_an_older_excel_csv_and_a_rounded_total_are_read(books: Books) -> None:
    books.write(
        LOCAL.replace("₹", "").replace("Traders", "Café").replace("11,800.00", "11,800.40"),
        encoding="cp1252",
    )
    ready = books.ready()
    assert ready.data.vendors[0].name == "Local Café"
    assert (ready.rounded_off, ready.data.register[0].total_paise) == (1, 11_800_00)


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("not json", "not a readable JSON"),
        ("[" * 100_000, "not a readable JSON"),
        ("[]", "no GSTR-2B documents"),
        ('{"fp": "042026", "b2b": []}', "no GSTR-2B documents"),
        (portal(gstin=""), "whose GSTR-2B"),
        (portal(gstin="33AAAAA"), "not a valid GSTIN"),
        (portal("132026"), "not a month"),
        (portal("052026"), "before it is made"),
        (portal(b2b={}), "not a list"),
        (portal(b2b=[from_("")]), "no GSTIN"),
        (portal(b2b=[from_(V_IN.gstin, bill(dt=None))]), "not a date"),
        (portal(b2b=[from_(V_IN.gstin, bill(items=[]))]), "no taxable value"),
        (portal(b2b=[from_(V_IN.gstin, bill(items=[{"txval": -5}]))]), "not an amount"),
        (portal(b2b=[from_(V_IN.gstin, bill(pos="Tamil Nadu"))]), "state code"),
        (portal(cdnr=[from_(V_IN.gstin, note(kind="X"), key="nt")]), "neither C nor D"),
    ],
)
def test_an_unexpected_gstr2b_is_refused(books: Books, content: Any, message: str) -> None:
    books.portal(content)
    with pytest.raises(BadFile, match=message):
        books.prepare()
    assert not books.root.exists()


def test_a_split_gstr2b_is_joined_but_never_mixed(books: Books) -> None:
    first, second = (
        portal(b2b=[from_(V_IN.gstin, bill())]),
        portal(b2b=[from_(V_OUT.gstin, far_bill())], impg=[{"boenum": 1}], docRejdata=[]),
    )
    books.portal(first, second)
    ready = books.ready()
    assert len(ready.data.gstr2b) == 2
    assert ready.not_read == {"impg": 1}
    books.portal(first, portal("032026"))
    with pytest.raises(BadFile, match="different business or month"):
        books.prepare()


def test_two_businesses_never_share_a_folder(books: Books) -> None:
    books.check(books.ready())
    books.portal(portal(gstin=OTHER_VALID_GSTIN))
    with pytest.raises(BadFile, match="separate folder"):
        books.prepare()


def test_a_supplier_name_cannot_run_as_a_formula(books: Books) -> None:
    books.write(LOCAL.replace("Local Traders", "=cmd()"), FAR)
    with pytest.raises(NeedsAnswers):
        books.prepare()
    saved = (books.root / "answers" / "suppliers.csv").read_text(encoding="utf-8-sig")
    assert ",'=cmd()," in saved


@given(st.integers(min_value=0, max_value=10**13))
def test_every_amount_survives_being_written_and_read(paise: int) -> None:
    assert values.paise(f"{Decimal(paise) / 100:,.2f}") == paise


# --- real records stay real, and stay here ---


@pytest.fixture
def private(books: Books, monkeypatch: pytest.MonkeyPatch) -> Books:
    monkeypatch.setattr(guards, "PRIVATE_DIR", books.folder)
    return books


def _command(books: Books) -> list[str]:
    return [
        *("check-books", "--name", "My Shop", "--on", "25-05-2026"),
        *("--purchases", str(books.folder / "p.csv"), "--books", str(books.root)),
        *(x for p in books.parts for x in ("--gstr2b", str(p))),
    ]


def test_the_command_asks_then_checks(private: Books) -> None:
    asked = runner.invoke(app, _command(private))
    assert asked.exit_code == 2 and "suppliers.csv" in asked.output
    private.answer("suppliers.csv", "20-05-2026")
    done = runner.invoke(app, _command(private))
    assert done.exit_code == 0, done.output
    assert "waiting for your approval: 2 (₹17,700.00)" in done.output
    assert "already paid are not caught" in done.output


def test_real_books_are_refused_outside_the_private_folder(books: Books) -> None:
    result = runner.invoke(app, _command(books))
    assert result.exit_code == 2 and "Refused" in result.output
    assert not books.root.exists()


def test_nothing_made_up_happens_to_real_books(private: Books) -> None:
    private.check(private.ready())
    url = f"sqlite:///{(private.root / 'pakkapay.db').as_posix()}"
    common = ["--batch", "1", "--data", str(private.root), "--db-url", url]
    for command in ("pay", "follow-up"):
        result = runner.invoke(app, [command, *common])
        assert result.exit_code == 2 and "real records" in result.output, command
    factory = make_session_factory(make_engine(url))
    with pytest.raises(guards.RealRecordsError):
        run_follow_up(factory, private.root, 1, CFG)
    with pytest.raises(guards.PrivacyError):
        guards.assert_cloud_allowed(private.root, "groq")


def test_the_pages_do_not_call_real_books_made_up(private: Books) -> None:
    private.write(LOCAL, FAR, f"{OTHER_VALID_GSTIN},New Co,N-1,10-04-2026,100,9,9,0,118")
    private.check(private.ready())
    url = f"sqlite:///{(private.root / 'pakkapay.db').as_posix()}"
    word = "a test pass phrase"
    write_atomically(
        make_session_factory(make_engine(url)), lambda s: add_user(s, "Asha", Role.APPROVER, word)
    )
    with TestClient(create_app(url, webhook_secret="", data_dir=private.root)) as client:
        assert client.get("/auth/people").json() == {"demo_people": [], "own_books": True}
        assert client.get("/batches/1/context").status_code == 401
        client.post("/auth/sign-in", json={"name": "Asha", "password": word})
        context = client.get("/batches/1/context").json()
    assert context["own_books"] is True
    known = {s["name"]: s["filing_known"] for s in context["suppliers"]}
    assert known == {"Local Traders": True, "Far Mills": True, "New Co": False}


def test_the_made_up_dataset_is_not_labelled_as_real(tmp_path: Path) -> None:
    client = TestClient(
        create_app(f"sqlite:///{(tmp_path / 'a.db').as_posix()}", webhook_secret="")
    )
    with client:
        assert client.get("/auth/people").json()["own_books"] is False


def test_the_rupee_sign_survives_a_windows_pipe(private: Books) -> None:
    """Windows gives a pipe the cp1252 encoding, which has no rupee sign."""
    code = (
        "import sys; from pathlib import Path; from invoiceguard import guards; "
        "guards.PRIVATE_DIR = Path(sys.argv.pop(1)); from invoiceguard.cli import app; app()"
    )
    private.ready()
    done = subprocess.run(
        [sys.executable, "-c", code, str(private.folder), *_command(private)],
        capture_output=True,
        env=os.environ | {"PYTHONIOENCODING": "cp1252"},
        check=False,
    )
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    assert "(₹17,700.00)" in done.stdout.decode("utf-8")
