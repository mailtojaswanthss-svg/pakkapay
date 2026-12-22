"""Held GST a month later: released only when safe, only once, only by a person.

Also the public demo, which is built from it: visitors must never meet.
"""

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from invoiceguard.api import SANDBOX_COOKIE, create_app
from invoiceguard.approval import queue
from invoiceguard.auth import name_key
from invoiceguard.config import load_rate_table, load_settings
from invoiceguard.data_gen.files import load_batch
from invoiceguard.data_gen.generate import generate_dataset
from invoiceguard.db.audit import verify_chain, write_atomically
from invoiceguard.db.models import ApprovedInstruction, LedgerPayout, Payout, QueueItem, User
from invoiceguard.db.session import make_engine, make_session_factory
from invoiceguard.demo_seed import SETUP_PEOPLE, build_seed
from invoiceguard.demo_site import DEMO_PEOPLE, DemoSite
from invoiceguard.evaluation.arms import ARM_RULES_ONLY, rules_only
from invoiceguard.followup import NothingToFollowUp, origin, run_follow_up
from invoiceguard.payouts.executor import execute_batch
from invoiceguard.payouts.ledger import SimulatedLedger
from invoiceguard.policy import Rules

CFG = load_settings()
RULES = Rules.from_settings(CFG)
Factory = sessionmaker[Session]


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    data = tmp_path_factory.mktemp("data")
    generate_dataset(CFG.data_gen, load_rate_table(), data)
    return build_seed(tmp_path_factory.mktemp("seed"), data, CFG, ARM_RULES_ONLY, rules_only)


@pytest.fixture
def records(built: tuple[Path, Path], tmp_path: Path) -> Path:
    shutil.copytree(built[0], tmp_path / "records")
    return tmp_path / "records"


@pytest.fixture
def factory(built: tuple[Path, Path], tmp_path: Path) -> Factory:
    shutil.copyfile(built[1], tmp_path / "copy.db")
    return make_session_factory(make_engine(f"sqlite:///{(tmp_path / 'copy.db').as_posix()}"))


def items(f: Factory, batch: int) -> dict[str, QueueItem]:
    with f() as s:
        return {q.invoice_id: q for q in queue.batch_queue(s, batch)}


def approve_all(f: Factory, batch: int) -> int:
    waiting = [q for q in items(f, batch).values() if q.state == queue.PENDING]
    for q in waiting:
        write_atomically(
            f,
            lambda s, q=q: queue.approve(  # type: ignore[misc]
                s,
                q.id,
                approver="Owner",
                decision_hash=q.decision_hash,
                release_paise=q.release_paise,
                second_approval_above=RULES.second_approval_above,
            ),
        )
    return len(waiting)


def pay(f: Factory, records: Path, batch: int) -> dict[str, int]:
    return dict(execute_batch(f, SimulatedLedger(f), load_batch(records, batch), RULES).states)


def test_every_paisa_held_is_either_released_or_still_held(factory: Factory) -> None:
    before, after = items(factory, 1), items(factory, 101)
    held = {i: q.document["hold_paise"] for i, q in before.items() if q.document["hold_paise"]}
    assert set(after) == set(held)
    for invoice_id, q in after.items():
        assert q.release_paise + q.document["hold_paise"] == held[invoice_id]
    states = {q.state for q in after.values()}
    assert states == {queue.PENDING, queue.NO_PAYOUT}  # some fixed, some not; none paid by itself


def test_gst_is_released_only_with_a_matching_row_and_a_filed_return(
    factory: Factory, records: Path
) -> None:
    data = load_batch(records, 101)
    gstins = {v.vendor_id: v.gstin for v in data.vendors}
    filings = {f.supplier_gstin: f for f in data.filings}
    invoices = {i.invoice_id: i for i in data.register}
    for q in items(factory, 101).values():
        if not q.release_paise:
            continue
        inv = invoices[q.invoice_id]
        gstin = gstins[inv.vendor_id]
        assert filings[gstin].gstr3b_filed_by(data.info.as_of)
        assert any(
            r.supplier_gstin == gstin
            and r.invoice_number == inv.invoice_number
            and r.tax_paise >= inv.tax_paise - 100 * CFG.matcher.amount_tolerance
            for r in data.gstr2b
        )


def test_no_invoice_is_ever_paid_more_than_its_total(factory: Factory, records: Path) -> None:
    n = approve_all(factory, 101)
    assert pay(factory, records, 101) == {"CONFIRMED": n}
    assert pay(factory, records, 101) == {"CONFIRMED": n}  # again: nothing new goes out
    data = load_batch(records, 1)
    total = {i.invoice_id: i.total_paise for i in data.register}
    with factory() as s:
        rows = s.execute(
            select(LedgerPayout.invoice_id, func.sum(LedgerPayout.amount_paise)).group_by(
                LedgerPayout.invoice_id
            )
        ).all()
        assert verify_chain(s).ok
    assert rows and all(paid <= total[i] for i, paid in rows)
    released = {i for i, q in items(factory, 101).items() if q.release_paise}
    prior = {p.invoice_number for p in data.prior_payouts}
    number = {i.invoice_id: i.invoice_number for i in data.register}
    paid = dict(rows)
    assert all(paid[i] == total[i] for i in released if number[i] not in prior)  # and in full


def test_the_next_month_looks_only_at_what_is_still_held(factory: Factory, records: Path) -> None:
    approve_all(factory, 101)
    pay(factory, records, 101)
    number, _ = run_follow_up(factory, records, 1, CFG)
    assert number == 102 and origin(102) == origin(1) == 1
    still = {i for i, q in items(factory, 101).items() if q.document["hold_paise"]}
    assert set(items(factory, 102)) == still


def test_gst_already_waiting_is_not_queued_twice(factory: Factory, records: Path) -> None:
    waiting = {i for i, q in items(factory, 101).items() if q.state == queue.PENDING}
    run_follow_up(factory, records, 1, CFG)
    assert waiting and not waiting & set(items(factory, 102))


def test_a_returned_first_payment_stops_the_gst(factory: Factory, records: Path) -> None:
    approve_all(factory, 101)
    broken = next(i for i, q in items(factory, 101).items() if q.release_paise)
    with factory() as s:
        s.scalars(select(Payout).filter_by(batch=1, invoice_id=broken)).one().state = "REVERSED"
        s.commit()
    assert pay(factory, records, 101)["REFUSED"] == 1
    with factory() as s:
        p = s.scalars(select(Payout).filter_by(batch=101, invoice_id=broken)).one()
        assert p.state == "REFUSED" and "came back" in (p.last_error or "")


def test_nothing_to_follow_up(factory: Factory, records: Path) -> None:
    with pytest.raises(NothingToFollowUp, match="itself a follow-up"):
        run_follow_up(factory, records, 101, CFG)
    with pytest.raises(NothingToFollowUp, match="no paid invoice"):
        run_follow_up(factory, records, 2, CFG)
    write_atomically(factory, lambda s: queue.set_kill_switch(s, 1, set_by="O", reason="r"))
    with pytest.raises(NothingToFollowUp, match="stopped"):
        run_follow_up(factory, records, 1, CFG)


# --- the public demo -------------------------------------------------------------------------


def visit(site: DemoSite, records: Path) -> TestClient:
    return TestClient(create_app(webhook_secret="", data_dir=records, demo=site))


def test_the_seed_holds_no_right_answers_and_no_way_in(built: tuple[Path, Path]) -> None:
    records, seed = built
    assert sorted(p.name for p in records.iterdir()) == [
        "batch_1", "batch_101", "buyer.json", "vendors.csv",
    ]  # fmt: skip
    with make_session_factory(make_engine(f"sqlite:///{seed.as_posix()}"))() as s:
        users = {u.name: u for u in s.scalars(select(User))}
        assert all(u.password_hash is None for u in users.values())
        assert all(users[n].disabled for n in SETUP_PEOPLE)


def test_visitors_never_see_each_other(built: tuple[Path, Path], tmp_path: Path) -> None:
    site = DemoSite(built[1], tmp_path / "copies")
    with visit(site, built[0]) as a:
        assert a.get("/batches").status_code == 401
        typed = {"name": "Asha Rao", "password": "x"}
        assert a.post("/auth/sign-in", json=typed).status_code == 401
        assert a.post("/auth/demo", json={"name": SETUP_PEOPLE[0]}).status_code == 404
        a.post("/auth/demo", json={"name": "Asha Rao"}).raise_for_status()
        first = a.cookies[SANDBOX_COOKIE]
        a.post("/batches/1/kill", json={"reason": "rude words"}).raise_for_status()
        a.post("/auth/demo", json={"name": "Vikram Shah"}).raise_for_status()
        assert a.cookies[SANDBOX_COOKIE] == first  # changing person keeps your copy
        assert a.get("/batches/1/queue").json()["kill_switch"]["set_by"] == "Asha Rao"

        a.cookies.clear()  # another visitor, same server
        a.post("/auth/demo", json={"name": "Asha Rao"}).raise_for_status()
        assert a.cookies[SANDBOX_COOKIE] != first
        assert a.get("/batches/1/queue").json()["kill_switch"] is None


@pytest.mark.parametrize("bad", ["../seed", "0" * 32, "", "C:/x"])
def test_a_made_up_copy_name_opens_nothing(
    built: tuple[Path, Path], tmp_path: Path, bad: str
) -> None:
    site = DemoSite(built[1], tmp_path / "copies")
    assert site.find(bad) is None
    assert site.open(bad)[0] != bad
    site.close()


def test_old_copies_are_cleared(built: tuple[Path, Path], tmp_path: Path) -> None:
    site = DemoSite(built[1], tmp_path / "copies", limit=2)
    first, _ = site.open(None)
    for _ in range(2):
        site.open(None)
    assert site.find(first) is None
    assert len(list((tmp_path / "copies").iterdir())) == 2
    site.close()
    assert not list((tmp_path / "copies").iterdir())


def test_demo_names_are_different_people() -> None:
    assert len({name_key(n) for n, _ in DEMO_PEOPLE}) == len(DEMO_PEOPLE)


def test_the_seed_approved_only_held_invoices(factory: Factory) -> None:
    with factory() as s:
        approved = {(i.batch, i.invoice_id) for i in s.scalars(select(ApprovedInstruction))}
    held = {(1, i) for i, q in items(factory, 1).items() if q.document["hold_paise"]}
    assert approved == held
