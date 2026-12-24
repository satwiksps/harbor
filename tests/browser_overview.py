"""The Overview and the settings, with browser-local answers.

Run with REEVE_URL=http://127.0.0.1:5175 uv run python -m tests.browser_overview.
"""

import asyncio
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect

from tests.console_sample import answers
from tests.deployed_config import console_url, output_path

BASE = console_url("http://127.0.0.1:5175")
OUT = output_path(Path(__file__).resolve().parents[1], "overview")


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    checks, errors, asked, sent = [], [], [], []
    known = answers()

    async def answer(route):
        url = urlsplit(route.request.url)
        path = url.path.removeprefix("/api")
        if route.request.method != "GET":
            sent.append((path, route.request.post_data_json))
        if path == "/approvals" and "status=decided" in url.query:
            path += "?decided"
        if path == "/overview":
            asked.append(parse_qs(url.query))
        status, body = 200, known.get(path, {})
        if path == "/auth/password":
            wrong = route.request.post_data_json["current"] != "the old password"
            status = 403 if wrong else 200
            body = {"detail": "The current password is wrong"} if wrong else {"status": "changed"}
        await route.fulfill(status=status, json=body)

    def passed(name):
        checks.append(name)
        print("PASS", name, flush=True)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(
            viewport={"width": 1280, "height": 900}, timezone_id="Asia/Kolkata", locale="en-GB"
        )
        await context.route("**/api/**", answer)
        page = await context.new_page()
        page.set_default_timeout(10_000)
        page.on("pageerror", lambda error: errors.append(str(error)))

        await page.goto(BASE)
        waiting = page.get_by_role("region", name="3 changes are waiting for you")
        await expect(waiting.get_by_role("article")).to_have_count(3)
        first = waiting.get_by_role("article").first
        await expect(first).to_contain_text("Refund 1,450.00 INR on order 1042")
        await expect(first.locator("del")).to_contain_text("0.00")
        await expect(first.locator("ins")).to_contain_text("1,450.00 INR")
        await expect(page).to_have_title("(3) Overview | Reeve")
        await first.get_by_role("link", name="Review: Refund").click()
        await expect(page.locator("#approval-request-1")).to_be_focused()
        passed("What waits comes first, with its values, and leads to the decision")

        await page.goto(BASE + "/#overview")
        numbers = page.get_by_role("region", name="Last 7 days")
        await expect(numbers.locator(".measure > strong")).to_have_text(["18", "277", "6"])
        # Browsers differ in what they call this zone.
        assert asked[-1]["days"] == ["7"]
        assert asked[-1]["zone"][0] in {"Asia/Kolkata", "Asia/Calcutta"}
        rows = numbers.get_by_role("table", name="Changes made by day").get_by_role("row")
        await expect(rows).to_have_count(7)
        await numbers.locator(".column").nth(2).hover()
        await expect(numbers.locator(".column-tip").nth(2)).to_contain_text("5 changes")
        await page.get_by_role("button", name="30 days").click()
        await expect(page.get_by_role("region", name="Last 30 days")).to_be_visible()
        assert asked[-1]["days"] == ["30"]
        passed("Days are counted where the reader is, and every bar can be read as a number")

        recent = page.get_by_role("region", name="Latest changes")
        await expect(recent).to_contain_text("by the rule “Small refunds”")
        await expect(recent).to_contain_text("approved by Asha Rao")
        await expect(recent).to_contain_text("A coupon with this code exists already.")
        await expect(recent.get_by_text("Nothing has changed.")).to_have_count(0)
        places = page.get_by_role("region", name="Stores and services")
        for state in ("Connected", "Paused", "Not reachable", "Did not answer within 8 seconds"):
            await expect(places).to_contain_text(state)
        passed("The latest changes say why they were allowed, and stores how they are")

        known.update(answers(fresh=True))
        await page.reload()
        start = page.get_by_role("region", name="Get started")
        await expect(start.get_by_role("listitem")).to_have_count(4)
        await expect(page.get_by_role("button", name="30 days")).to_have_count(0)
        known["/servers"] = answers()["/servers"]
        known["/overview"]["setup"]["has_client"] = True
        await page.reload()
        await expect(start.get_by_label("Done")).to_have_count(2)
        await expect(start.get_by_role("link", name="Connect a store")).to_have_count(0)
        await start.get_by_role("link", name="Add a rule").click()
        await expect(page.get_by_role("heading", name="Rules", exact=True)).to_be_visible()
        await expect(page).to_have_title("Rules | Reeve")
        passed("A new installation shows the steps, and ticks off what is done")

        await page.goto(BASE + "/#settings")
        await page.get_by_role("button", name="Change password").click()
        dialog = page.get_by_role("dialog", name="Change password")
        await dialog.get_by_label("Current password").fill("a wrong guess")
        await dialog.get_by_label("New password").fill("a much better one")
        await dialog.get_by_role("button", name="Change password").click()
        await expect(dialog.get_by_role("alert")).to_contain_text("current password is wrong")
        await dialog.get_by_label("Current password").fill("the old password")
        await dialog.get_by_role("button", name="Change password").click()
        await expect(dialog).to_have_count(0)
        await expect(page.get_by_text("Other browsers were signed out.")).to_be_visible()
        assert sent[-1] == (
            "/auth/password",
            {"current": "the old password", "new": "a much better one"},
        )
        passed("People can change their own password")
        await browser.close()

    report = {"checks": checks, "javascript_errors": errors}
    (OUT / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    assert not errors, report


if __name__ == "__main__":
    asyncio.run(main())
