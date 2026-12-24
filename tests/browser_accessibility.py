"""Long content, scrolling and lost connections, with browser-local answers.

browser_pages checks contrast, names and layout of every page. These are the
situations that the sample workspace there does not have.
"""

import asyncio
import json
from pathlib import Path

from playwright.async_api import async_playwright, expect

from tests.console_fixtures import sign_out
from tests.console_sample import answers
from tests.deployed_config import console_url, output_path

ROOT = Path(__file__).resolve().parents[1]
BASE = console_url("http://127.0.0.1:4173")
OUT = output_path(ROOT, "accessibility")
LONG = "Regional fulfilment and returns for the northern warehouse, second floor"


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    checks, errors, unexpected = [], [], []
    known = answers()
    known["/chat/confirm"] = {"message": "Taken back.", "tool_calls": []}
    known["/auth/logout"] = (503, {"detail": "Sign-out temporarily unavailable"})
    known["/servers"] = [
        {**known["/servers"][0], "name": LONG, "url": "https://x.example.test/" + "a" * 90}
    ]
    connections = known["/servers"]

    async def answer(route):
        path = route.request.url.partition("/api")[2].partition("?")[0]
        if path not in known:
            unexpected.append(path)
            await route.fulfill(status=404, json={"detail": "Unexpected test request"})
            return
        body = known[path]
        status, body = body if isinstance(body, tuple) else (200, body)
        await route.fulfill(status=status, json=body)

    def check(label):
        checks.append(label)
        print("PASS", label, flush=True)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(reduced_motion="reduce")
        await context.route("**/api/**", answer)
        page = await context.new_page()
        page.set_default_timeout(10_000)
        page.on("pageerror", lambda error: errors.append(str(error)))
        start = page.get_by_role("heading", name="What do you want to know?")
        conversation = page.locator(".conversation")
        composer = page.get_by_label("Message the Reeve assistant", exact=True)

        await page.set_viewport_size({"width": 1248, "height": 640})
        await page.goto(BASE + "/#assistant")
        await expect(start).to_be_visible()
        assert await conversation.evaluate("node => node.scrollTop") == 0
        await composer.fill("\n".join(["Check the store catalog."] * 30))
        # A long draft grows only so far, and leaves the conversation in view.
        assert await conversation.evaluate("node => node.clientHeight") > 200
        await page.get_by_role("button", name="Send message", exact=True).click()
        await expect(page.get_by_role("heading", name="Review this action")).to_be_visible()
        await page.wait_for_function("document.querySelector('.conversation').scrollTop > 0")
        assert await page.evaluate("window.scrollY") == 0, "The whole page scrolled"
        await page.get_by_role("button", name="Cancel action", exact=True).click()
        await page.get_by_role("button", name="New chat", exact=True).click()
        await page.get_by_role("button", name="Start new chat", exact=True).click()
        await expect(start).to_be_visible()
        await expect(conversation).to_have_js_property("scrollTop", 0)
        check("Only the conversation scrolls, and a new chat starts at the top")

        for width in (320, 390, 768, 1024, 1440):
            await page.set_viewport_size({"width": width, "height": 900})
            for name in ("overview", "assistant", "stores", "activity", "rules", "clients"):
                await page.goto(f"{BASE}/#{name}")
                await expect(page.get_by_role("heading", level=1)).to_be_visible()
                extra = await page.evaluate("document.documentElement.scrollWidth - innerWidth")
                assert extra <= 0, f"{name} is {extra}px too wide at {width}px"
            await page.goto(BASE + "/#stores")
            await page.get_by_role("button", name=f"Remove {LONG}").click()
            dialog = page.get_by_role("dialog")
            await expect(dialog).to_be_visible()
            assert await dialog.evaluate("node => node.scrollWidth <= node.clientWidth"), width
            await page.keyboard.press("Escape")
            await expect(dialog).to_have_count(0)
        check("Long names and addresses fit from 320 to 1440 pixels, also in dialogs")

        await page.set_viewport_size({"width": 1280, "height": 900})
        await page.goto(BASE + "/#people")
        team = page.get_by_role("region", name="Your team", exact=True)
        former = team.get_by_text("Former Colleague", exact=True)
        await expect(team.get_by_role("row")).to_have_count(4)
        await team.get_by_role("button", name="Show deactivated (1)").click()
        await expect(former).to_be_visible()
        await team.get_by_role("button", name="Hide deactivated").click()
        await expect(former).to_have_count(0)
        check("People who left are out of the way until someone asks for them")

        known["/servers"] = (503, {"detail": "Connections unavailable"})
        await page.goto(BASE + "/#assistant")
        await page.reload()
        await expect(page.get_by_role("alert")).to_contain_text("Connection status is unavailable.")
        known["/servers"] = connections
        await page.get_by_role("button", name="Try again", exact=True).click()
        await expect(page.get_by_role("alert")).to_have_count(0)
        await expect(page.get_by_role("link", name=LONG)).to_be_visible()
        check("A lost connection list says so, and comes back on request")

        await sign_out(page)
        await expect(page.locator(".toast.danger")).to_contain_text(
            "Sign-out temporarily unavailable"
        )
        await expect(page.get_by_role("heading", name="Assistant", exact=True)).to_be_visible()
        await page.get_by_role("button", name="Dismiss notification").click()
        check("A failed sign-out is an error, and keeps the workspace")

        known.update(answers(role="member"))
        known["/auth/me"]["user"] = {**known["/auth/me"]["user"], "name": "A" * 100}
        await page.set_viewport_size({"width": 320, "height": 720})
        await page.reload()
        await expect(page.get_by_text("You can use the tools your team shares.")).to_be_visible()
        assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        await page.set_viewport_size({"width": 1280, "height": 720})
        assert await page.locator(".shell-side").evaluate(
            "node => node.scrollWidth <= node.clientWidth"
        )
        check("Members read what they can do, and a long name fits everywhere")
        await browser.close()

    report = {"checks": checks, "javascript_errors": errors, "unexpected_requests": unexpected}
    (OUT / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    assert not errors and not unexpected, report


if __name__ == "__main__":
    asyncio.run(main())
