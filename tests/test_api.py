"""The API: upload, read, decide, and H5 (only the human decision route approves).

Uses text PDFs from the committed sample dataset, so no GPU or LLM is needed.
"""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import func, select

from invoiceguard.api import create_app
from invoiceguard.config import PROJECT_ROOT
from invoiceguard.db import models

FILES = PROJECT_ROOT / "data" / "synthetic" / "sample" / "files"
CLEAN_PDF = FILES / "INV000001.pdf"  # no injected error


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    app = create_app(
        db_url=f"sqlite:///{(tmp_path / 'api.db').as_posix()}",
        upload_dir=tmp_path / "uploads",
        second_reading=False,
    )
    with TestClient(app) as test_client:
        yield test_client


def upload(client: TestClient, path: Path = CLEAN_PDF, name: str | None = None) -> Response:
    with path.open("rb") as fh:
        return client.post("/invoices", files={"file": (name or path.name, fh)})


def approved_rows(client: TestClient) -> int:
    with client.app.state.sessions() as session:  # type: ignore[attr-defined]
        invoices = session.scalar(select(func.count()).where(models.Invoice.status == "approved"))
        approvals = session.scalar(select(func.count()).where(models.Approval.status == "approved"))
    return int(invoices or 0) + int(approvals or 0)


def codes(review: dict[str, Any]) -> list[str]:
    return [f["code"] for f in review["findings"] if f["severity"] != "info"]


def test_a_clean_invoice_is_checked_and_waits_for_a_person(client: TestClient) -> None:
    r = upload(client)
    assert r.status_code == 201, r.text
    review = r.json()
    assert review["status"] == "needs_review"
    assert review["engine"] == "pdf_text"
    assert codes(review) == []
    assert review["matching"]["po_match"] == "exact"
    assert review["risk"] is not None and review["risk"]["flagged"] is False
    assert review["fields"]["invoice_number"]["value"]


def test_uploading_the_same_file_twice_is_a_duplicate(client: TestClient) -> None:
    first = upload(client).json()
    second = upload(client, name="renamed.pdf").json()
    assert "DUPLICATE" in codes(second)
    duplicate = next(f for f in second["findings"] if f["code"] == "DUPLICATE")
    assert first["id"] in duplicate["message"]
    assert duplicate["explanation"]


def test_approving_despite_errors_needs_a_note_and_decisions_are_final(client: TestClient) -> None:
    upload(client)
    dup = upload(client).json()["id"]
    url = f"/invoices/{dup}/decision"
    no_note = client.post(url, json={"decision": "approve", "reviewer": "Asha"})
    assert no_note.status_code == 422
    assert "note" in no_note.json()["detail"]
    ok = client.post(url, json={"decision": "approve", "reviewer": "Asha", "note": "Agreed rebill"})
    assert ok.status_code == 200
    assert ok.json()["review"]["status"] == "approved"
    assert ok.json()["decision"]["reviewer"] == "Asha"
    again = client.post(url, json={"decision": "reject", "reviewer": "Ravi"})
    assert again.status_code == 409


def test_every_step_is_in_the_audit_trail_and_the_chain_verifies(client: TestClient) -> None:
    invoice_id = upload(client).json()["id"]
    client.post(f"/invoices/{invoice_id}/decision", json={"decision": "reject", "reviewer": "Asha"})
    trail = client.get(f"/invoices/{invoice_id}").json()["audit"]
    assert [(e["actor"], e["action"]) for e in trail] == [
        ("agent", "invoice_reviewed"),
        ("human", "human_decision"),
    ]
    assert client.get("/audit/verify").json() == {
        "ok": True,
        "checked": 2,
        "first_bad_id": None,
        "reason": None,
    }


def test_only_the_human_decision_route_can_approve(client: TestClient) -> None:
    """H5: call every other route; nothing gets approved. Then the decision route does."""
    invoice_id = upload(client).json()["id"]
    upload(client)  # a second upload: history, duplicate check
    called = {
        ("POST", "/invoices"),
        ("GET", "/invoices"),
        ("GET", "/invoices/{invoice_id}"),
        ("GET", "/health"),
        ("GET", "/audit/verify"),
    }
    for method, path in called - {("POST", "/invoices")}:
        r = client.request(method, path.replace("{invoice_id}", invoice_id))
        assert r.status_code == 200, (path, r.text)
    # Every route the API documents (FastAPI keeps router routes out of app.routes).
    spec = client.get("/openapi.json").json()["paths"]
    routes = {(method.upper(), path) for path, ops in spec.items() for method in ops}
    assert routes - called == {("POST", "/invoices/{invoice_id}/decision")}, "new route: add it"
    assert approved_rows(client) == 0

    r = client.post(
        f"/invoices/{invoice_id}/decision", json={"decision": "approve", "reviewer": "A"}
    )
    assert r.status_code == 200
    assert approved_rows(client) == 2  # the invoice row and its approval row


def test_only_one_place_in_the_code_records_a_decision() -> None:
    """H5, statically: record_decision is defined in store.py and called only from api.py."""
    users = sorted(
        p.name
        for p in (PROJECT_ROOT / "src").rglob("*.py")
        if "record_decision(" in p.read_text(encoding="utf-8")
    )
    assert users == ["api.py", "store.py"]


def test_bad_uploads_are_refused_with_a_plain_reason(client: TestClient, tmp_path: Path) -> None:
    text = tmp_path / "notes.txt"
    text.write_text("hello", encoding="utf-8")
    fake_pdf = tmp_path / "fake.pdf"
    fake_pdf.write_bytes(b"\x89PNG\r\n\x1a\nnot a pdf")
    empty = tmp_path / "empty.png"
    empty.write_bytes(b"")
    assert upload(client, text).status_code == 415
    assert upload(client, fake_pdf).status_code == 415
    assert upload(client, empty).status_code == 422


def test_unknown_or_malformed_invoice_ids(client: TestClient) -> None:
    assert client.get("/invoices/UP-0000000000").status_code == 404
    assert client.get("/invoices/../../etc").status_code == 404
    assert client.get("/invoices/not-an-id").status_code == 422
    body = {"decision": "approve", "reviewer": "  "}
    assert client.post("/invoices/UP-0000000000/decision", json=body).status_code == 422


def test_the_queue_lists_uploads_newest_first(client: TestClient) -> None:
    first = upload(client).json()["id"]
    second = upload(client, FILES / "INV000003.pdf").json()["id"]
    queue = client.get("/invoices").json()
    assert [row["id"] for row in queue] == [second, first]
    assert queue[0]["status"] == "needs_review"


def test_the_review_shows_what_was_printed_next_to_what_was_read(client: TestClient) -> None:
    number = upload(client).json()["fields"]["invoice_number"]
    assert number["printed"] and number["value"]
    assert number["note"] is None  # a text PDF needs no repair
