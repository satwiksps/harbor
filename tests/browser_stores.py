"""Connecting, editing and sharing a store, against browser-local answers.

No real store or credentials are used. Run with
REEVE_URL=http://127.0.0.1:5175 uv run python -m tests.browser_stores.
"""

import asyncio
import copy
import json
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect

from tests.console_fixtures import OVERVIEW
from tests.deployed_config import console_url, output_path

BASE = console_url("http://127.0.0.1:5175")
OUT = output_path(Path(__file__).resolve().parents[1], "stores")
KEY, SECRET = "ck_fixture_0123456789", "cs_fixture_0123456789"
TOOLS = [
    ("list_orders", False, False),
    ("get_order_customer", False, True),
    ("refund_order", True, False),
]
STORE = {
    "id": "tea",
    "name": "Tea & Co",
    "slug": "tea-co",
    "kind": "woocommerce",
    "url": "https://shop.example.com",
    "enabled": True,
    "status": "Connected",
    "auth_type": "api_key",
    "store": {"name": "Tea & Co", "currency": "INR", "timezone": "Asia/Kolkata"},
    "tools": [
        {
            "name": name,
            "description": f"What {name} does",
            "inputSchema": {"type": "object"},
            "permission": "write" if changes or personal else "read",
            "changes": changes,
            "personal": personal,
        }
        for name, changes, personal in TOOLS
    ],
}


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    checks, errors, unexpected = [], [], []
    state = {"servers": [], "sent": [], "role": "admin", "refuse": None}

    async def fixture(route):
        path, method = urlsplit(route.request.url).path, route.request.method
        if path.startswith("/api/stores") and method in {"POST", "PATCH"}:
            body = route.request.post_data_json
            state["sent"].append((method, body))
            if state["refuse"]:
                await route.fulfill(status=422, json={"detail": state["refuse"]})
                return
            store = copy.deepcopy(STORE)
            store["name"] = body.get("name", store["name"])
            state["servers"] = [store]
            await route.fulfill(status=201 if method == "POST" else 200, json=store)
            return
        answers = {
            "/api/auth/me": {
                "user": {
                    "id": "1",
                    "name": "Asha Rao",
                    "email": "asha@example.test",
                    "role": state["role"],
                },
                "csrf_token": "fixture-only",
            },
            "/api/approvals": {"items": [], "total": 0},
            "/api/overview": OVERVIEW,
            "/api/health": {
                "status": "ok",
                "chat_configured": True,
                "store_url": "",
                "gateway_url": BASE + "/mcp",
            },
            "/api/servers": state["servers"],
        }
        if path not in answers or method != "GET":
            unexpected.append(f"{method} {path}")
            await route.fulfill(status=400, json={"detail": "Unexpected fixture request"})
            return
        await route.fulfill(json=answers[path])

    def passed(name):
        checks.append(name)
        print("PASS", name, flush=True)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(
            viewport={"width": 1280, "height": 900}, reduced_motion="reduce"
        )
        await context.route("**/api/**", fixture)
        page = await context.new_page()
        page.set_default_timeout(10_000)
        page.on("pageerror", lambda error: errors.append(str(error)))

        async def button(name):
            return page.get_by_role("button", name=name, exact=True)

        await page.goto(BASE + "/#stores")
        await expect(page.get_by_text("No store yet", exact=True)).to_be_visible()
        await (await button("Connect a store")).first.click()
        dialog = page.get_by_role("dialog", name="Connect a WooCommerce store")
        address = dialog.get_by_label("Store address", exact=True)
        await expect(address).to_be_focused()
        link = dialog.get_by_role("link", name="Open that page in your store")
        await expect(link).to_have_count(0)
        for typed, expected in {
            "shop.example.com": "https://shop.example.com",
            "https://example.com/shop/wp-admin/index.php": "https://example.com/shop",
        }.items():
            await address.fill(typed)
            assert (await link.get_attribute("href")).startswith(
                expected + "/wp-admin/admin.php?page=wc-settings"
            )
        for typed in ("javascript:alert(1)", "ftp://shop.example.com", "not an address", "shop"):
            await address.fill(typed)
            await expect(link).to_have_count(0)
        passed("The form links to the key page of the address being typed, and to nothing else")

        await address.fill("shop.example.com")
        await dialog.get_by_label("Consumer key", exact=True).fill(KEY)
        secret = dialog.get_by_label("Consumer secret", exact=True)
        await secret.fill(SECRET)
        assert await secret.get_attribute("type") == "password"
        await expect(dialog.get_by_role("checkbox")).to_be_checked()
        await page.screenshot(path=OUT / "connect.png")
        state["refuse"] = "The store did not accept these keys."
        await dialog.get_by_role("button", name="Connect store", exact=True).click()
        await expect(dialog.get_by_role("alert")).to_contain_text("did not accept these keys")
        await expect(address).to_have_value("shop.example.com")
        await expect(secret).to_have_value(SECRET)
        passed("A refused store explains why and keeps what was typed")

        state["refuse"] = None
        await dialog.get_by_role("button", name="Connect store", exact=True).click()
        await expect(dialog).to_have_count(0)
        await expect(page.get_by_text("Tea & Co connected.")).to_be_visible()
        assert state["sent"][-1] == (
            "POST",
            {
                "url": "shop.example.com",
                "consumer_key": KEY,
                "consumer_secret": SECRET,
                "team_can_read": True,
            },
        )
        await expect(page.get_by_text("WooCommerce, INR, Asia/Kolkata")).to_be_visible()
        assert SECRET not in await page.content() and KEY not in await page.content()
        passed("A connected store shows its currency and time zone, and never its keys")

        await page.locator(".connection-tools summary").first.click()
        for name, changes, personal in TOOLS:
            row = page.locator(".tool-row").filter(has=page.get_by_text(name, exact=True))
            await expect(row.get_by_text("Makes changes")).to_have_count(int(changes))
            await expect(row.get_by_text("Customer details")).to_have_count(int(personal))
            chosen = "Administrators" if changes or personal else "Whole team"
            await expect(row.get_by_role("combobox").locator("option:checked")).to_have_text(chosen)
        await page.screenshot(path=OUT / "tools.png", full_page=True)
        passed("Tools say when they make changes or show customer details")

        await page.get_by_role("button", name="Edit Tea & Co", exact=True).click()
        editor = page.get_by_role("dialog", name="Edit store")
        await editor.get_by_label("Name", exact=True).fill("Tea shop")
        await editor.get_by_role("button", name="Save changes", exact=True).click()
        await expect(editor).to_have_count(0)
        assert state["sent"][-1] == ("PATCH", {"name": "Tea shop"})
        await page.get_by_role("button", name="Edit Tea shop", exact=True).click()
        await editor.get_by_label("Store address", exact=True).fill("https://new.example.com")
        sent = len(state["sent"])
        await editor.get_by_role("button", name="Save changes", exact=True).click()
        # The browser holds the form back until the new store's keys are there.
        await expect(editor).to_be_visible()
        assert len(state["sent"]) == sent
        await expect(editor.get_by_text("counts as a different store")).to_be_visible()
        await editor.get_by_label("Consumer key", exact=True).fill(KEY)
        await editor.get_by_label("Consumer secret", exact=True).fill(SECRET)
        await editor.get_by_role("button", name="Save changes", exact=True).click()
        await expect(editor).to_have_count(0)
        assert state["sent"][-1][1] == {
            "url": "https://new.example.com",
            "consumer_key": KEY,
            "consumer_secret": SECRET,
        }
        passed("Edits send only what changed, and a new address needs its own keys")

        await page.set_viewport_size({"width": 320, "height": 720})
        await page.locator(".tool-row").first.wait_for()
        for step in ("card", "dialog"):
            if step == "dialog":
                await (await button("Connect a store")).first.click()
                await expect(dialog).to_be_visible()
            sizes = await page.evaluate(
                "[document.documentElement.scrollWidth, innerWidth, "
                "...[...document.querySelectorAll('dialog')].flatMap("
                "n => [n.scrollWidth - n.clientWidth])]"
            )
            assert sizes[0] <= sizes[1] and all(extra <= 0 for extra in sizes[2:]), (step, sizes)
            await page.screenshot(path=OUT / f"phone-{step}.png", full_page=True)
        await page.keyboard.press("Escape")
        await expect(dialog).to_have_count(0)
        passed("The card and form fit a 320 pixel phone")

        state["role"] = "member"
        await page.set_viewport_size({"width": 1280, "height": 900})
        await page.reload()
        await expect(page.get_by_text("WooCommerce, INR, Asia/Kolkata")).to_be_visible()
        for name in ("Connect a store", "Add MCP server", "Edit Tea & Co"):
            await expect(await button(name)).to_have_count(0)
        await page.locator(".connection-tools summary").first.click()
        await expect(page.locator(".tool-row").get_by_text("Whole team")).to_have_count(1)
        await expect(page.locator(".tool-row").get_by_text("Admin only")).to_have_count(2)
        passed("Members see what they can use and cannot change it")
        await browser.close()

    report = {"checks": checks, "javascript_errors": errors, "unexpected_requests": unexpected}
    (OUT / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    assert not errors and not unexpected, report


if __name__ == "__main__":
    asyncio.run(main())
