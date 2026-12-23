"""Photograph the running demo for the video: sharp pictures plus where each part sits.

uv run invoiceguard demo --port 8131        # in another terminal
uv run python video/capture.py
"""

import json
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

HERE = Path(__file__).parent
SHOTS = HERE / "shots"
SITE = "http://127.0.0.1:8131"
SIZE = {"width": 1440, "height": 810}


def main() -> None:
    SHOTS.mkdir(exist_ok=True)
    spots: dict[str, dict[str, list[float]]] = {}

    def shot(page: Page, name: str, **marks: str) -> None:
        page.evaluate("document.activeElement?.blur(); scrollTo(0, 0)")
        page.wait_for_timeout(600)
        page.screenshot(path=SHOTS / f"{name}.png", full_page=True)
        spots[name] = {}
        for label, selector in marks.items():
            box = page.locator(selector).first.bounding_box()
            assert box, f"{name}: nothing at {selector}"
            spots[name][label] = [round(box[k]) for k in ("x", "y", "width", "height")]

    def open_payment(page: Page, show: str, words: str) -> None:
        page.goto(f"{SITE}/#/payments?show={show}")
        page.locator("#search").fill(words)
        page.wait_for_timeout(300)
        page.locator("#list button").first.click()
        page.wait_for_timeout(700)

    def enter(page: Page, name: str) -> None:
        page.get_by_role("button", name=name).click()
        page.locator("#who").filter(has_text=name).wait_for()
        page.wait_for_timeout(600)

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_context(viewport=SIZE, device_scale_factor=2).new_page()
        page.set_default_timeout(8000)
        page.goto(SITE)
        page.wait_for_selector(".people-list button")
        shot(page, "door", asha=".people-list button")
        enter(page, "Asha Rao")
        shot(
            page,
            "overview",
            figure=".hero .figure",
            stopped=".two .sheet",
            bar="main > .sheet",
        )
        open_payment(page, "held", "ASW00292")
        shot(page, "asked", table=".compare", head="#voucher h1", checks=".checks")
        open_payment(page, "no_payout", "ASW00304")
        shot(page, "refused", checks=".checks")
        page.goto(f"{SITE}/#/payments?show=pending")
        page.locator("#search").fill("")
        page.locator(".find select").select_option("amount")
        page.locator("#list button").first.click()
        approve = page.locator("#voucher").get_by_role("button", name="Approve ₹")
        approve.scroll_into_view_if_needed()
        page.wait_for_timeout(500)
        shot(page, "big_0", button="#voucher .buttons button")
        approve.click()
        page.get_by_text("It needs one more person").wait_for()
        shot(page, "big_1", button="#voucher .buttons button")
        approve.click()
        page.get_by_role("alert").filter(has_text="another person").wait_for()
        shot(page, "big_2", alert="#voucher [role=alert]:not([hidden])")
        page.get_by_role("button", name="Sign out").click()
        enter(page, "Vikram Shah")
        page.goto(f"{SITE}/#/payments?show=second")
        page.wait_for_timeout(500)
        approve.click()
        page.get_by_text("Approved by Asha Rao and Vikram Shah").first.wait_for()
        shot(page, "big_3", who="#voucher :text('Approved by Asha Rao and Vikram Shah')")
        page.locator("#batch").select_option(index=1)
        page.goto(f"{SITE}/#/overview")
        page.get_by_text("GST still held").wait_for()
        shot(page, "later", figure=".hero .figure", ready=".hero .second")
        browser.close()
    (SHOTS / "spots.json").write_text(json.dumps(spots, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
