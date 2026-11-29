"""The review screen, run with Streamlit's AppTest against the real API in-process.

`httpx.Client` is pointed at a FastAPI TestClient, so the screen talks to the
real routes without starting any server.
"""

from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from invoiceguard.api import create_app
from invoiceguard.config import PROJECT_ROOT
from invoiceguard.ui import plain

UI = PROJECT_ROOT / "src" / "invoiceguard" / "ui.py"
PDF = PROJECT_ROOT / "data" / "synthetic" / "sample" / "files" / "INV000001.pdf"
TIMEOUT_S = 60


@pytest.fixture
def api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    app = create_app(
        db_url=f"sqlite:///{(tmp_path / 'ui.db').as_posix()}",
        upload_dir=tmp_path / "uploads",
        second_reading=False,
    )
    with TestClient(app) as client:
        monkeypatch.setattr(httpx, "Client", lambda **_: client)
        yield client


def upload(client: TestClient) -> str:
    with PDF.open("rb") as fh:
        return str(client.post("/invoices", files={"file": (PDF.name, fh)}).json()["id"])


def screen(selected: str | None = None) -> AppTest:
    at = AppTest.from_file(str(UI), default_timeout=TIMEOUT_S)
    if selected:
        at.session_state["selected"] = selected
    return at.run()


def submit(at: AppTest, label: str) -> AppTest:
    button = next(b for b in at.button if b.label == label)
    return button.click().run()


def test_the_screen_lists_the_queue_and_asks_to_pick_an_invoice(api: TestClient) -> None:
    upload(api)
    at = screen()
    assert not at.exception
    assert any("Needs review" in b.label for b in at.sidebar.button)
    assert at.info[0].value == "Upload an invoice, or pick one from the queue."


def test_a_reviewer_sees_the_finding_and_records_a_decision(api: TestClient) -> None:
    upload(api)
    duplicate = upload(api)
    at = screen(duplicate)
    assert not at.exception
    assert any("DUPLICATE" in m.value for m in at.markdown)
    assert at.radio[0].value is None  # no decision is preselected

    at.radio[0].set_value("approve")
    at.text_input[0].set_value("Asha")
    at = submit(at, "Record decision")
    assert any("needs a note" in e.value for e in at.error)

    at.radio[0].set_value("reject")
    at = submit(at, "Record decision")
    assert not at.exception
    assert at.info[0].value == "Rejected by Asha. Decisions are final."


def test_a_clean_invoice_shows_every_check_passed(api: TestClient) -> None:
    at = screen(upload(api))
    assert not at.exception
    assert at.success[0].value.startswith("Every check passed")
    assert at.metric[0].label == "Risk score"


def test_without_the_api_the_screen_says_how_to_start_it(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    offline = httpx.Client(transport=httpx.MockTransport(refuse), base_url="http://127.0.0.1:1")
    monkeypatch.setattr(httpx, "Client", lambda **_: offline)
    at = screen()
    assert "Can't reach the API" in at.error[0].value


def test_the_hosted_demo_shows_its_note(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVOICEGUARD_DEMO_NOTE", "Public demo: text PDFs only.")
    at = screen()
    assert at.warning[0].value == "Public demo: text PDFs only."


def test_text_from_an_invoice_is_shown_literally_not_as_a_link() -> None:
    assert plain("[pay here](http://evil.example)") == r"\[pay here\]\(http\://evil\.example\)"
    assert plain(":red[urgent] $x$") == r"\:red\[urgent\] \$x\$"
    assert plain("CIX00002") == "CIX00002"
    assert plain(None) == ""
