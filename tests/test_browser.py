"""The app in a real browser: what a person clicks, end to end.

Uses a browser already on the machine (Edge on Windows, Chrome elsewhere), so nothing
is downloaded. Set BROWSER_CHANNEL to use another.
"""

import os
import socket
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fastapi import FastAPI
from playwright.sync_api import Page, Route, expect

from invoiceguard import guards
from invoiceguard.api import create_app
from invoiceguard.auth import Role, add_user
from invoiceguard.books import load
from invoiceguard.config import load_rate_table, load_settings
from invoiceguard.data_gen.generate import generate_dataset
from invoiceguard.db.audit import write_atomically
from invoiceguard.db.migrate import upgrade_to_head
from invoiceguard.db.session import make_engine, make_session_factory
from invoiceguard.demo_seed import build_seed
from invoiceguard.demo_site import DemoSite
from invoiceguard.evaluation.arms import ARM_RULES_ONLY, rules_only

pytestmark = pytest.mark.browser
CFG = load_settings()
EXAMPLE = Path("examples/own_books")


@pytest.fixture(scope="session")
def browser_type_launch_args(browser_type_launch_args: dict[str, Any]) -> dict[str, Any]:
    default = "msedge" if sys.platform == "win32" else "chrome"
    return browser_type_launch_args | {"channel": os.environ.get("BROWSER_CHANNEL", default)}


@pytest.fixture(scope="session")
def browser_context_args(browser_context_args: dict[str, Any]) -> dict[str, Any]:
    return browser_context_args | {"viewport": {"width": 1440, "height": 900}}


@contextmanager
def serve(app: FastAPI) -> Iterator[str]:
    listener = socket.create_server(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{listener.getsockname()[1]}"
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    data: Path = tmp_path_factory.mktemp("data")
    generate_dataset(CFG.data_gen, load_rate_table(), data)
    folder = tmp_path_factory.mktemp("site")
    records, seed = build_seed(folder, data, CFG, ARM_RULES_ONLY, rules_only)
    app = create_app(webhook_secret="", data_dir=records, demo=DemoSite(seed, folder / "copies"))
    with serve(app) as address:
        yield address


@pytest.fixture
def app(page: Page, site: str) -> Iterator[Page]:
    """The sign-in page. Any script error in the test fails it."""
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(site)
    yield page
    assert errors == []


def enter(page: Page, name: str) -> None:
    page.get_by_role("button", name=name).click()
    expect(page.locator("#who")).to_contain_text(name)


def test_approve_one_payment_and_reject_another(app: Page) -> None:
    enter(app, "Asha Rao")
    app.get_by_role("link", name="Review 1").click()
    voucher = app.locator("#voucher")
    voucher.get_by_role("button", name="Approve ₹").click()
    expect(voucher).to_contain_text("Approved by Asha Rao")
    # An ordinary payment has no follow-up note; it once showed the word "false" instead.
    assert not {"false", "null", "undefined"} & set(voucher.inner_text().split())
    voucher.get_by_role("button", name="Review the next one").click()
    voucher.get_by_role("button", name="Reject").click()
    app.get_by_label("Reason").fill("<img src=x onerror=alert(1)>")
    app.locator("#ask-ok").click()
    expect(voucher).to_contain_text("Rejected by Asha Rao")
    expect(voucher).to_contain_text("<img src=x")  # shown as text, not run
    assert voucher.locator("img").count() == 0


def test_a_large_payment_needs_two_people(app: Page) -> None:
    enter(app, "Asha Rao")
    app.goto(app.url.split("#")[0] + "#/payments?show=pending")
    app.locator(".find select").select_option("amount")
    app.locator("#list button").first.click()
    voucher = app.locator("#voucher")
    supplier = voucher.locator("h1").inner_text()
    voucher.get_by_role("button", name="Approve ₹").click()
    expect(voucher).to_contain_text("It needs one more person")
    voucher.get_by_role("button", name="Approve ₹").click()
    expect(voucher.get_by_role("alert")).to_contain_text("another person")

    app.get_by_role("button", name="Sign out").click()
    enter(app, "Vikram Shah")
    app.goto(app.url.split("#")[0] + "#/payments?show=second")
    expect(voucher.locator("h1")).to_have_text(supplier)
    voucher.get_by_role("button", name="Approve ₹").click()
    expect(voucher).to_contain_text("Approved by Asha Rao and Vikram Shah")


def test_a_viewer_has_no_buttons_to_decide(app: Page) -> None:
    enter(app, "Neha Iyer")
    app.goto(app.url.split("#")[0] + "#/payments?show=pending")
    expect(app.locator("#voucher")).to_contain_text("You can only look")
    expect(app.get_by_role("button", name="Approve ₹")).to_have_count(0)
    expect(app.get_by_role("button", name="Stop payments")).to_be_hidden()


def test_held_gst_can_be_released_a_month_later(app: Page) -> None:
    enter(app, "Asha Rao")
    app.get_by_label("Batch").select_option("101")
    expect(app.locator(".hero")).to_contain_text("Now safe, waiting for approval")
    app.get_by_role("link", name="Review 1").click()
    voucher = app.locator("#voucher")
    expect(voucher).to_contain_text("this GST was held in batch 1")
    voucher.get_by_role("button", name="Approve ₹").click()
    expect(voucher).to_contain_text("Approved by Asha Rao")


def test_the_stop_button_shows_only_once_it_works(app: Page) -> None:
    """A click while the batch was still loading used to do nothing, silently."""
    held: list[Route] = []
    app.route("**/batches/*/queue", held.append)
    enter(app, "Asha Rao")
    stop = app.get_by_role("button", name="Stop payments")
    expect(app.get_by_label("Batch")).to_have_value("1")
    expect(stop).to_be_hidden()
    held[0].continue_()
    stop.click()
    expect(app.get_by_label("Reason")).to_be_visible()


def test_stopping_a_batch_stops_approvals(app: Page) -> None:
    enter(app, "Asha Rao")
    app.get_by_role("button", name="Stop payments").click()
    app.get_by_label("Reason").fill("wrong month")
    app.locator("#ask-ok").click()
    expect(app.locator("#stopped")).to_contain_text("Asha Rao stopped this batch: wrong month")
    app.goto(app.url.split("#")[0] + "#/payments?show=pending")
    expect(app.get_by_role("button", name="Approve ₹")).to_be_disabled()


@pytest.mark.parametrize("width", [375, 1440])
def test_every_page_opens_and_fits(app: Page, width: int) -> None:
    app.set_viewport_size({"width": width, "height": 800})
    enter(app, "Asha Rao")
    for name in ("Overview", "Payments", "Suppliers", "Activity"):
        app.locator("#nav").get_by_role("link", name=name).click()
        expect(app.locator("main")).to_have_class(name.lower())
        expect(app.locator("main")).not_to_be_empty()
        assert app.evaluate("document.documentElement.scrollWidth <= innerWidth"), name
        words = app.locator("main").inner_text().split("\n")  # an empty part must show nothing
        assert not {"false", "null", "undefined", "NaN"} & set(words), name


def test_a_business_sees_its_own_books_and_what_was_set_aside(
    page: Page, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The example in the README, from the two files to the page."""
    monkeypatch.setattr(guards, "PRIVATE_DIR", tmp_path)
    answers = tmp_path / "answers"
    answers.mkdir()
    lakshmi, far, sagar = "33AAAPL1234C1ZL", "27AABCF5678D1ZK", "29AAGCS4321E1ZI"
    filed = ((lakshmi, "20-05-2026"), (far, "not filed"), (sagar, "20-05-2026"))
    (answers / "suppliers.csv").write_text(
        "Supplier GSTIN,Month,GSTR-3B filed on\n"
        + "".join(f"{gstin},2026-04,{when}\n" for gstin, when in filed)
    )
    (answers / "credit_notes.csv").write_text(
        f"Supplier GSTIN,Note number,Reduces\n{lakshmi},LH/CN/3,LH/117\n"
    )
    ready = load.prepare(
        tmp_path,
        name="Example Shop",
        purchases_file=EXAMPLE / "purchases.csv",
        gstr2b_files=[EXAMPLE / "gstr2b.json"],
        payments_file=None,
        as_of=date(2026, 5, 25),
        heldout_batch=CFG.data_gen.heldout_batch,
    )
    url = upgrade_to_head(f"sqlite:///{(tmp_path / 'books.db').as_posix()}")
    factory = make_session_factory(make_engine(url))
    load.save_and_check(tmp_path, ready, factory, CFG)
    word = "a test pass phrase"
    write_atomically(factory, lambda s: add_user(s, "Asha", Role.APPROVER, word))

    with serve(create_app(url, webhook_secret="", data_dir=tmp_path)) as address:
        page.goto(address)
        expect(page.locator("#door .demo")).to_contain_text("Your own books")
        page.get_by_label("Name").fill("Asha")
        page.get_by_label("Password").fill(word)
        page.get_by_role("button", name="Sign in").click()
        main = page.locator("main")
        expect(main).to_contain_text("₹16,920.00")
        expect(main).to_contain_text("credit note LH/CN/3 reduces it")
        expect(main).to_contain_text("pay it from your bank")
        expect(page.locator("body")).not_to_contain_text("made-up")
        if shots := os.environ.get("SCREENSHOTS"):
            page.screenshot(path=Path(shots) / "own_books.png", full_page=True)
        page.locator("#nav").get_by_role("link", name="Suppliers").click()
        kumar = page.get_by_role("row").filter(has_text="Kumar Transport")
        expect(kumar).to_contain_text("Unknown")  # nobody was asked, so nothing is claimed
