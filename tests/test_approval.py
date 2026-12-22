"""Phase 8: the approval queue, the kill switch, and bound B8 (only a person approves).

Every test queues dev batch 1 (rules only) through the real pipeline, then
talks to the API. The held-out batch is never read.
"""

import hashlib
import hmac
import json
import re
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from invoiceguard import auth
from invoiceguard.api import SESSION_COOKIE, create_app
from invoiceguard.approval import queue
from invoiceguard.config import PROJECT_ROOT, load_rate_table, load_settings
from invoiceguard.data_gen.files import load_batch
from invoiceguard.data_gen.generate import generate_dataset
from invoiceguard.db.audit import verify_chain, write_atomically
from invoiceguard.db.models import ApprovedInstruction, AuditEvent, KillSwitch, QueueItem
from invoiceguard.evaluation.arms import ARM_RULES_ONLY, rules_only
from invoiceguard.pipeline import BatchRecord, run_batch

CFG = load_settings()
WEBHOOK_SECRET = "whsec-for-tests-only"
PEOPLE = ("Owner", "Asha", "Vikram")


@pytest.fixture(scope="module")
def dataset(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("dataset")
    generate_dataset(CFG.data_gen, load_rate_table(), out)
    return out


@pytest.fixture
def client(dataset: Path, tmp_path: Path) -> Iterator[TestClient]:
    url = f"sqlite:///{(tmp_path / 'queue.db').as_posix()}"
    with TestClient(
        create_app(url, webhook_secret=WEBHOOK_SECRET, data_dir=dataset)
    ) as c:  # startup runs the migrations
        c.app.state.done = run_batch(  # type: ignore[attr-defined]
            factory(c), load_batch(dataset, 1), CFG, ARM_RULES_ONLY, rules_only
        )
        c.app.state.tokens = write_atomically(factory(c), sign_everyone_in)  # type: ignore[attr-defined]
        be(c, "Owner")
        yield c


def sign_everyone_in(s: Session) -> dict[str, str]:
    approver = auth.Role.APPROVER
    return {n: auth.start_session(s, auth.add_user(s, n, approver, None)) for n in PEOPLE}


def be(c: TestClient, name: str) -> None:
    """From now on this client is `name`'s browser."""
    c.cookies.set(SESSION_COOKIE, c.app.state.tokens[name])  # type: ignore[attr-defined]


def factory(c: TestClient) -> sessionmaker[Session]:
    f: sessionmaker[Session] = c.app.state.sessions  # type: ignore[attr-defined]
    return f


def done(c: TestClient) -> BatchRecord:
    record: BatchRecord = c.app.state.done  # type: ignore[attr-defined]
    return record


def instructions(c: TestClient) -> int:
    with factory(c)() as s:
        return s.scalar(select(func.count()).select_from(ApprovedInstruction)) or 0


def events(c: TestClient, action: str) -> list[AuditEvent]:
    with factory(c)() as s:
        return list(s.scalars(select(AuditEvent).where(AuditEvent.action == action)))


def items(c: TestClient, state: str | None = None) -> list[dict[str, Any]]:
    body = c.get("/batches/1/queue").json()
    return [i for i in body["items"] if state is None or i["state"] == state]


def approve(c: TestClient, item: dict[str, Any], **over: object) -> Any:
    be(c, str(over.pop("approver", "Owner")))
    body = {
        "decision_hash": item["decision_hash"],
        "release_paise": item["document"]["release_paise"],
    } | over
    return c.post(f"/decisions/{item['id']}/approve", json=body)


def reject(c: TestClient, item: dict[str, Any], **over: object) -> Any:
    be(c, str(over.pop("approver", "Owner")))
    body = {"decision_hash": item["decision_hash"], "reason": "no"} | over
    return c.post(f"/decisions/{item['id']}/reject", json=body)


# --- the queue ---------------------------------------------------------------------


def test_every_decision_is_queued_and_only_money_moves_need_a_person(client: TestClient) -> None:
    body = client.get("/batches/1/queue").json()
    decisions = {d.invoice_id: d for d in done(client).run.decisions}
    assert len(body["items"]) == len(decisions) == 200
    moving = {i for i, d in decisions.items() if d.release_paise > 0}
    pending = {i["document"]["invoice_id"] for i in body["items"] if i["state"] == "pending"}
    assert pending == moving and body["pending"] == done(client).queued == len(moving)
    for item in body["items"]:
        doc = item["document"]
        d = decisions[doc["invoice_id"]]
        assert (doc["action"], doc["release_paise"], doc["hold_paise"]) == (
            d.action.value,
            d.release_paise,
            d.hold_paise,
        )
        assert item["decision_hash"] == queue.document_hash(doc)
        if doc["action"] in ("BLOCK", "ESCALATE"):
            assert item["state"] == "no_payout"
    assert body["kill_switch"] is None
    assert instructions(client) == 0  # queuing approves nothing


def test_an_approval_covers_exactly_what_was_shown(client: TestClient) -> None:
    item = items(client, "pending")[0]
    r = approve(client, item)
    assert r.status_code == 200, r.text
    out = r.json()["instruction"]
    assert out["amount_paise"] == item["document"]["release_paise"]
    assert out["approver"] == "Owner" and out["invoice_id"] == item["document"]["invoice_id"]
    after = next(i for i in items(client) if i["id"] == item["id"])
    assert after["state"] == "approved" and after["decided_by"] == "Owner"
    (event,) = events(client, "approved")
    assert event.actor == "human"
    assert event.outputs["document"] == item["document"]  # the review document is on record
    assert event.outputs["decision_hash"] == item["decision_hash"]
    assert client.get("/audit/verify").json()["ok"] is True


@pytest.mark.parametrize(
    ("over", "code"),
    [
        ({"decision_hash": "0" * 64}, 409),  # not the decision that was shown
        ({"release_paise": 1}, 409),  # not the amount that was shown
        ({"set_by": "Asha"}, 422),  # a name in the request is refused, not ignored
        ({"decision_hash": "short"}, 422),
        ({"release_paise": 0}, 422),
    ],
    ids=["other-hash", "other-amount", "no-name", "bad-hash", "zero"],
)
def test_a_mismatched_approval_is_refused_and_writes_nothing(
    client: TestClient, over: dict[str, object], code: int
) -> None:
    item = items(client, "pending")[0]
    before = verify_chain_count(client)
    assert approve(client, item, **over).status_code == code
    assert instructions(client) == 0 and verify_chain_count(client) == before


def verify_chain_count(c: TestClient) -> int:
    check = c.get("/audit/verify").json()
    assert check["ok"]
    return int(check["checked"])


def test_what_cannot_be_approved(client: TestClient) -> None:
    item = items(client, "pending")[0]
    assert approve(client, item).status_code == 200
    assert approve(client, item).status_code == 409  # not twice
    blocked = items(client, "no_payout")[0]
    assert approve(client, blocked, release_paise=1).status_code == 409  # moves no money
    missing = dict(item, id=999_999)
    assert approve(client, missing).status_code == 404
    assert instructions(client) == 1


def test_a_decision_that_changed_after_review_cannot_be_approved(
    client: TestClient, dataset: Path
) -> None:
    item = items(client, "pending")[0]
    data = load_batch(dataset, 1)
    d = next(
        x for x in done(client).run.decisions if x.invoice_id == item["document"]["invoice_id"]
    )
    changed = d.model_copy(update={"release_paise": d.release_paise - 100, "note": "re-run"})
    write_atomically(
        factory(client), lambda s: queue.enqueue(s, 1, ARM_RULES_ONLY, [changed], data.register)
    )
    assert approve(client, item).status_code == 409  # the hash the reviewer saw is stale
    fresh = next(i for i in items(client) if i["id"] == item["id"])
    assert fresh["decision_hash"] != item["decision_hash"]
    assert approve(client, fresh).status_code == 200  # reviewed again, approved
    assert instructions(client) == 1


def test_rerunning_a_batch_keeps_decided_items(client: TestClient, dataset: Path) -> None:
    first, second = items(client, "pending")[:2]
    assert approve(client, first).status_code == 200
    assert reject(client, second).status_code == 200
    again = run_batch(factory(client), load_batch(dataset, 1), CFG, ARM_RULES_ONLY, rules_only)
    assert again.queued == done(client).queued - 2
    states = {i["id"]: i["state"] for i in items(client)}
    assert (states[first["id"]], states[second["id"]]) == ("approved", "rejected")
    assert instructions(client) == 1


def test_a_rejection_is_recorded_with_its_reason(client: TestClient) -> None:
    item = items(client, "pending")[0]
    r = reject(client, item, reason="vendor disputes the invoice")
    assert r.status_code == 200 and r.json()["state"] == "rejected"
    (event,) = events(client, "rejected")
    assert event.actor == "human" and event.outputs["reason"] == "vendor disputes the invoice"
    assert approve(client, item).status_code == 409
    assert reject(client, items(client, "pending")[0], reason="").status_code == 422


# --- the kill switch ------------------------------------------------------------------


def test_the_kill_switch_stops_every_approval_in_its_batch(client: TestClient) -> None:
    pending = items(client, "pending")
    r = client.post("/batches/1/kill", json={"reason": "bank file wrong"})
    assert r.status_code == 200
    be(client, "Asha")
    again = client.post("/batches/1/kill", json={"reason": "again"})
    assert again.json() == r.json()  # setting it twice changes nothing
    assert len(events(client, "kill_switch")) == 1
    assert events(client, "kill_switch")[0].actor == "human"

    body = client.get("/batches/1/queue").json()
    assert body["kill_switch"]["set_by"] == "Owner"
    assert all(approve(client, i).status_code == 409 for i in pending[:5])
    assert instructions(client) == 0
    assert reject(client, pending[0]).status_code == 200  # a rejection moves no money
    assert client.get("/audit/verify").json()["ok"] is True


# --- bound B8: only a person, through the approval route, approves ----------------------


def signed_webhook(c: TestClient, reference_id: str) -> Any:
    """A correctly signed "it was paid" message: even that must not approve anything."""
    entity = {"id": "pout_1", "amount": 1, "status": "processed", "reference_id": reference_id}
    doc = {"event": "payout.processed", "payload": {"payout": {"entity": entity}}}
    raw = json.dumps(doc).encode()
    signature = hmac.new(WEBHOOK_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    headers = {"X-Razorpay-Signature": signature, "x-razorpay-event-id": "evt-b8"}
    return c.post("/webhooks/razorpayx", content=raw, headers=headers)


def test_b8_no_other_route_can_approve(client: TestClient) -> None:
    """v1's H5 test: call every other route; nothing is approved. Then the approval route is."""
    first, second = items(client, "pending")[:2]
    called = {
        ("GET", "/health"),
        ("GET", "/auth/people"),
        ("GET", "/auth/me"),
        ("POST", "/auth/sign-in"),
        ("POST", "/auth/demo"),
        ("POST", "/auth/sign-out"),
        ("GET", "/batches"),
        ("GET", "/batches/{batch}/queue"),
        ("GET", "/batches/{batch}/context"),
        ("GET", "/batches/{batch}/invoices/{invoice_id}/evidence"),
        ("GET", "/audit/events"),
        ("GET", "/batches/{batch}/payouts"),
        ("GET", "/batches/{batch}/invoices/{invoice_id}/history"),
        ("POST", "/decisions/{item_id}/reject"),
        ("POST", "/batches/{batch}/kill"),
        ("GET", "/audit/verify"),
        ("POST", "/webhooks/razorpayx"),
    }
    assert client.get("/health").status_code == 200
    assert client.get("/batches/1/queue").status_code == 200
    for path in (
        "/",
        "/batches",
        "/batches/1/payouts",
        "/batches/1/context",
        "/batches/1/invoices/b1-i0001/history",
        "/batches/1/invoices/b1-i0001/evidence",
        "/audit/events?batch=1",
    ):
        assert client.get(path).status_code == 200
    assert reject(client, second).status_code == 200
    assert client.post("/batches/2/kill", json={"reason": "r"}).status_code == 200
    assert client.get("/audit/verify").status_code == 200
    assert client.get("/auth/people").json() == {"demo_people": [], "own_books": False}
    assert client.get("/auth/me").json() == {"name": "Owner", "role": "approver"}
    assert client.post("/auth/demo", json={"name": "Asha Rao"}).status_code == 404
    wrong = {"name": "Owner", "password": "not a real one"}
    assert client.post("/auth/sign-in", json=wrong).status_code == 401
    assert client.post("/auth/sign-out").status_code == 200
    client.cookies.clear()
    be(client, "Asha")
    assert signed_webhook(client, first["document"]["invoice_id"]).status_code == 200
    spec = client.get("/openapi.json").json()["paths"]
    routes = {(method.upper(), path) for path, ops in spec.items() for method in ops}
    assert routes - called == {("POST", "/decisions/{item_id}/approve")}, "new route: add it"
    assert instructions(client) == 0

    assert approve(client, first, approver="Asha").status_code == 200
    assert instructions(client) == 1


def test_b8_no_other_function_can_approve(client: TestClient, dataset: Path) -> None:
    """Every other queue function, and the pipeline, leave the approved list empty."""
    data = load_batch(dataset, 1)
    d = done(client).run.decisions[0]
    inv = next(i for i in data.register if i.invoice_id == d.invoice_id)
    doc = queue.review_document(1, ARM_RULES_ONLY, d, inv)
    queue.document_hash(doc)
    run_batch(factory(client), data, CFG, ARM_RULES_ONLY, rules_only)
    pending = items(client, "pending")[0]

    def others(s: Session) -> None:
        queue.enqueue(s, 1, ARM_RULES_ONLY, done(client).run.decisions, data.register)
        queue.batch_queue(s, 1)
        queue.kill_switch(s, 1)
        queue.reject(
            s, pending["id"], approver="O", decision_hash=pending["decision_hash"], reason="r"
        )
        queue.set_kill_switch(s, 2, set_by="O", reason="r")

    write_atomically(factory(client), others)
    assert instructions(client) == 0


def test_b8_only_one_place_in_the_code_approves() -> None:
    """Statically: an instruction is built only in approval/queue.py, approved only from api.py."""
    src = list((PROJECT_ROOT / "src").rglob("*.py"))

    def users(pattern: str) -> list[str]:
        return sorted(p.name for p in src if re.search(pattern, p.read_text(encoding="utf-8")))

    assert users(r"(?<!class )ApprovedInstruction\(") == ["queue.py"]  # built, not defined
    assert users(r"queue\.approve\(") == ["api.py"]
    assert users(r"import[^\n]*\bapprove\b") == []  # no back door under another name


def test_the_app_migrates_a_new_database(tmp_path: Path) -> None:
    url = f"sqlite:///{(tmp_path / 'fresh.db').as_posix()}"
    with TestClient(create_app(url)) as c:
        c.app.state.tokens = write_atomically(factory(c), sign_everyone_in)  # type: ignore[attr-defined]
        be(c, "Owner")
        assert c.get("/batches/1/queue").json() == {
            "batch": 1,
            "kill_switch": None,
            "pending": 0,
            "items": [],
        }
        with factory(c)() as s:
            assert s.scalar(select(func.count()).select_from(QueueItem)) == 0
            assert s.get(KillSwitch, 1) is None
            assert verify_chain(s).ok


def test_a_document_edited_in_the_database_cannot_be_approved(client: TestClient) -> None:
    item = items(client, "pending")[0]
    with factory(client)() as s:
        row = s.get(QueueItem, item["id"])
        assert row is not None
        row.document = dict(row.document, release_paise=row.document["release_paise"] * 10)
        s.commit()  # the stored hash still matches what the reviewer saw; the document doesn't
    r = approve(client, item)
    assert r.status_code == 409 and "does not match its hash" in r.json()["detail"]
    assert instructions(client) == 0


# --- the web app --------------------------------------------------------------------------

UI = PROJECT_ROOT / "src/invoiceguard/ui"


def test_the_app_is_served_and_cannot_be_framed_or_run_foreign_scripts(client: TestClient) -> None:
    page = client.get("/")
    assert page.status_code == 200 and "Student demo on made-up data" in page.text
    policy = page.headers["content-security-policy"]
    assert "default-src 'self'" in policy and "frame-ancestors 'none'" in policy
    assert page.headers["cache-control"] == "no-cache"
    for script in UI.glob("*.js"):
        assert client.get(f"/{script.name}").status_code == 200
    assert client.get("/no-such-route").status_code == 404


def test_the_app_shows_every_field_an_approval_covers(client: TestClient) -> None:
    """The hash covers the whole document, so a field the screen hides would be approved unseen."""
    script = (UI / "payments.js").read_text(encoding="utf-8")
    voucher = script[script.index("function renderVoucher(") : script.index("function decide(")]
    voucher += (UI / "lib.js").read_text(encoding="utf-8")  # statusText(d) and split(d)
    voucher += script[script.index("function headline(") : script.index("const NEXT_STEP")]
    document = items(client)[0]["document"]
    assert [k for k in document if not re.search(rf"\bd\.{k}\b", voucher)] == []


def test_the_app_never_writes_html_from_data() -> None:
    """Invoice text and model output are untrusted; they may only be set as plain text."""
    scripts = {p.name: p.read_text(encoding="utf-8") for p in UI.glob("*.js")}
    assert len(scripts) >= 5
    for name, script in scripts.items():
        for unsafe in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
            assert unsafe not in script, name


def test_the_app_approves_from_one_place() -> None:
    calls = [p.name for p in UI.glob("*.js") if "/approve`" in p.read_text(encoding="utf-8")]
    assert calls == ["payments.js"]


def test_the_read_routes_tell_an_invoices_story(client: TestClient) -> None:
    first = items(client, "pending")[0]
    invoice_id = first["document"]["invoice_id"]
    assert client.get("/batches").json() == [1]
    assert client.get("/batches/1/payouts").json() == []
    assert approve(client, first).status_code == 200
    history = client.get(f"/batches/1/invoices/{invoice_id}/history").json()
    assert [e["action"] for e in history] == ["matched", "decided", "approved"]
    assert history[-1]["outputs"]["approver"] == "Owner"
    assert client.get(f"/batches/2/invoices/{invoice_id}/history").json() == []


def test_evidence_puts_the_books_next_to_the_matched_row(client: TestClient, dataset: Path) -> None:
    data = load_batch(dataset, 1)
    matched = next(i for i in items(client) if i["document"]["note"].startswith("matcher: EXACT"))
    invoice_id = matched["document"]["invoice_id"]
    proof = client.get(f"/batches/1/invoices/{invoice_id}/evidence").json()
    booked = next(i for i in data.register if i.invoice_id == invoice_id)
    assert proof["invoice"]["total_paise"] == booked.total_paise
    assert [r["role"] for r in proof["rows"]] == ["matched"]
    assert proof["rows"][0]["row"]["invoice_number"] == booked.invoice_number
    assert client.get("/batches/1/invoices/nope/evidence").status_code == 404


def test_supplier_records_say_only_what_was_known_on_the_run_date(client: TestClient) -> None:
    context = client.get("/batches/1/context").json()
    late = {
        i["document"]["vendor_id"]
        for i in items(client)
        if i["document"]["status"] == "SUPPLIER_3B_NOT_FILED"
    }
    filed = {s["vendor_id"]: s["gstr3b_filed_on"] for s in context["suppliers"]}
    assert late and all(filed[v] is None for v in late)
    assert all(day is None or day <= context["as_of"] for day in filed.values())


@pytest.mark.parametrize("path", ["context", "invoices/b3-i0001/evidence"])
def test_the_held_out_batch_is_not_read_through_the_app(
    client: TestClient, path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*_: object) -> None:
        raise AssertionError("read an unqueued batch")

    monkeypatch.setattr("invoiceguard.review_data.load_batch", forbidden)
    assert client.get(f"/batches/3/{path}").status_code == 404


def test_changed_or_missing_source_files_are_reported_not_shown(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, dataset: Path
) -> None:
    data = load_batch(dataset, 1)
    path = f"/batches/1/invoices/{data.register[0].invoice_id}/evidence"
    changed = data.register[0].model_copy(update={"invoice_number": "OTHER"})
    other = replace(data, register=[changed, *data.register[1:]])
    monkeypatch.setattr("invoiceguard.review_data.load_batch", lambda *_: other)
    assert client.get(path).status_code == 404

    def missing(*_: object) -> None:
        raise FileNotFoundError

    monkeypatch.setattr("invoiceguard.review_data.load_batch", missing)
    r = client.get("/batches/1/context")
    assert r.status_code == 404 and "not here" in r.json()["detail"]


def test_activity_pages_through_the_log_newest_first(client: TestClient) -> None:
    seen: list[int] = []
    before = ""
    while True:
        page = client.get(f"/audit/events?batch=1&limit=200{before}").json()
        seen += [e["id"] for e in page["events"]]
        if page["next_before"] is None:
            break
        before = f"&before={page['next_before']}"
    assert seen == sorted(seen, reverse=True)
    assert len(seen) == client.get("/audit/verify").json()["checked"]
    approve(client, items(client, "pending")[0])
    people = client.get("/audit/events?batch=1&action=approved").json()["events"]
    assert [e["actor"] for e in people] == ["human"]
    assert client.get("/audit/events?batch=2").json()["events"] == []
    assert client.get("/audit/events?batch=1&action=nonsense").status_code == 422


# --- B11: a large payment needs two different people -----------------------------------------

LIMIT = CFG.policy.second_approval_above * 100


def large(c: TestClient) -> dict[str, Any]:
    item = next(i for i in items(c, "pending") if i["document"]["release_paise"] > LIMIT)
    assert item["needs_second"] is True and item["first_approver"] is None
    return item


def test_b11_one_person_cannot_approve_a_large_payment(client: TestClient) -> None:
    item = large(client)
    first = approve(client, item, approver="Asha").json()
    assert first["instruction"] is None
    assert (first["item"]["state"], first["item"]["first_approver"]) == ("pending", "Asha")
    assert instructions(client) == 0 and len(events(client, "first_approved")) == 1
    r = approve(client, item, approver="Asha")
    assert r.status_code == 409 and "another person" in r.json()["detail"]
    assert instructions(client) == 0


def test_b11_a_second_person_completes_it(client: TestClient) -> None:
    item = large(client)
    approve(client, item, approver="Asha")
    done_ = approve(client, item, approver="Vikram").json()
    assert done_["instruction"]["approver"] == "Vikram"
    assert (done_["item"]["state"], done_["item"]["first_approver"]) == ("approved", "Asha")
    assert instructions(client) == 1
    assert client.get("/audit/verify").json()["ok"] is True


def test_b11_starts_only_above_the_limit(client: TestClient) -> None:
    item = large(client)
    amount = item["document"]["release_paise"]

    def approve_with(limit: int) -> bool:
        with factory(client)() as s:  # never committed
            return (
                queue.approve(
                    s,
                    item["id"],
                    approver="Asha",
                    decision_hash=item["decision_hash"],
                    release_paise=amount,
                    second_approval_above=limit,
                )
                is not None
            )

    assert approve_with(amount) is True  # exactly at the limit: one person is enough
    assert approve_with(amount - 1) is False


def test_b11_the_second_person_can_still_say_no_and_the_stop_still_works(
    client: TestClient,
) -> None:
    item = large(client)
    approve(client, item, approver="Asha")
    client.post("/batches/1/kill", json={"reason": "r"})
    assert approve(client, item, approver="Vikram").status_code == 409
    assert reject(client, item, approver="Vikram").status_code == 200
    assert instructions(client) == 0


def test_b11_a_changed_decision_forgets_the_first_approval(
    client: TestClient, dataset: Path
) -> None:
    item = large(client)
    approve(client, item, approver="Asha")
    data = load_batch(dataset, 1)
    decisions = done(client).run.decisions

    def requeue(change: dict[str, object]) -> dict[str, Any]:
        new = [
            d.model_copy(update=change) if d.invoice_id == item["document"]["invoice_id"] else d
            for d in decisions
        ]
        write_atomically(
            factory(client), lambda s: queue.enqueue(s, 1, ARM_RULES_ONLY, new, data.register)
        )
        return next(i for i in items(client) if i["id"] == item["id"])

    assert requeue({})["first_approver"] == "Asha"  # the same decision again: still valid
    assert requeue({"note": "changed"})["first_approver"] is None
