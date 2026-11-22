"""Approvals, rules and alerts in the console, against browser-local answers.

Nothing real is changed. Run with
REEVE_URL=http://127.0.0.1:5175 uv run python -m tests.browser_approvals.
"""

import asyncio
import copy
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect

from tests.console_fixtures import OVERVIEW
from tests.deployed_config import console_url, output_path

BASE = console_url("http://127.0.0.1:5175")
OUT = output_path(Path(__file__).resolve().parents[1], "approvals")


def moment(hours):
    return (datetime.now(UTC) + timedelta(hours=hours)).isoformat().replace("+00:00", "Z")


def request(number, **values):
    return {
        "id": number,
        "status": "waiting",
        "title": "Refund 330.00 INR on order 1042",
        "changes": [
            {"label": "Refunded, of 1150.00 INR", "from": "0.00", "to": "330.00"},
            {"label": "Covers", "from": None, "to": "1 x Assam tea"},
        ],
        "notes": ["The money goes back through Card. This cannot be undone."],
        "arguments": {"order_id": 42, "amount": "330"},
        "rules": ["Large refunds"],
        "requested_by": "Morgan Lee",
        "own": False,
        "client": "Claude Desktop",
        "server_name": "Tea & Co",
        "tool": "refund_order",
        "created_at": moment(-1),
        "expires_at": moment(23),
        "decided_at": None,
        "decided_by": None,
        "reason": None,
        "answer": None,
        "version": "v-" + number,
        "second_person": False,
        "can_approve": True,
        **values,
    }


SERVERS = [
    {
        "id": "tea",
        "name": "Tea & Co",
        "slug": "tea-co",
        "kind": "woocommerce",
        "url": "https://shop.example.com",
        "enabled": True,
        "status": "Connected",
        "store": {"name": "Tea & Co", "currency": "INR", "timezone": "Asia/Kolkata"},
        "tools": [
            {
                "name": name,
                "inputSchema": {"type": "object"},
                "permission": "read",
                "changes": changes,
                "personal": False,
            }
            for name, changes in (("refund_order", True), ("list_orders", False))
        ],
    }
]
MEMBERS = [
    {"id": "1", "name": "Asha Rao", "email": "asha@example.test", "role": "admin"},
    {"id": "2", "name": "Morgan Lee", "email": "morgan@example.test", "role": "member"},
]


class Workspace:
    """Answers the console's requests and keeps what it sends."""

    def __init__(self):
        self.role, self.waiting, self.decided = "admin", [], []
        self.rules, self.default, self.channels = [], "ask", []
        self.sent, self.unexpected, self.outcome = [], [], "done"
        self.trial = {"checked": 12, "matched": 2, "complete": True, "examples": []}

    async def answer(self, route):
        url, method = urlsplit(route.request.url), route.request.method
        path = url.path.removeprefix("/api")
        if method == "GET":
            body = self.read(path, parse_qs(url.query))
            if body is None:
                self.unexpected.append(path)
                await route.fulfill(status=404, json={"detail": "Not found"})
                return
            await route.fulfill(json=body)
            return
        body = route.request.post_data_json if route.request.post_data else None
        self.sent.append((method, path, body))
        status, answer = self.change(method, path.strip("/").split("/"), body)
        await route.fulfill(status=status, json=answer)

    def read(self, path, query):
        page = self.waiting if query.get("status", ["waiting"]) == ["waiting"] else self.decided
        person = MEMBERS[0] if self.role == "admin" else MEMBERS[1]
        return {
            "/auth/me": {"user": {**person, "role": self.role}, "csrf_token": "fixture"},
            "/health": {
                "status": "ok",
                "chat_configured": True,
                "store_url": "",
                "gateway_url": BASE + "/mcp",
            },
            "/servers": SERVERS,
            "/members": MEMBERS,
            "/overview": OVERVIEW,
            "/approvals": {"items": page, "total": len(page)},
            "/rules": {"default": self.default, "rules": self.rules},
            "/alerts": {"email_ready": False, "channels": self.channels},
        }.get(path)

    def change(self, method, parts, body):
        match method, parts:
            case "POST", ["approvals", number, decision]:
                item = next(item for item in self.waiting if item["id"] == number)
                if decision == "approve" and body["version"] != item["version"]:
                    return 409, {"detail": "This request changed. Review it again."}
                self.waiting.remove(item)
                item.update(
                    status=self.outcome if decision == "approve" else "rejected",
                    decided_by="Asha Rao",
                    decided_at=moment(0),
                    reason=(body or {}).get("reason") or None,
                    can_approve=False,
                    answer="Refunded 330.00 INR on order 1042 and returned the money."
                    if self.outcome == "done"
                    else "The connection broke. The change may have gone through.",
                )
                self.decided.insert(0, item)
                return 200, item
            case "PUT", ["rules", "default"]:
                self.default = body["effect"]
                return 200, {"default": self.default}
            case "POST", ["rules", "try"]:
                return 200, self.trial
            case "POST", ["rules"]:
                self.rules.append({"id": f"rule-{len(self.rules)}", **body})
                return 201, self.rules[-1]
            case "PUT", ["rules", number]:
                rule = next(rule for rule in self.rules if rule["id"] == number)
                rule.update(body)
                return 200, rule
            case "DELETE", ["rules", number]:
                self.rules = [rule for rule in self.rules if rule["id"] != number]
                return 200, {"status": "removed"}
            case "POST", ["alerts"]:
                channel = {
                    "id": "alert-1",
                    "kind": body["kind"],
                    "name": body["name"],
                    "target": "hooks.example.com",
                    "enabled": True,
                    "last_sent_at": None,
                    "last_error": None,
                }
                self.channels.append(channel)
                return 201, {"channel": channel, "secret": "reeve_wh_fixture"}
            case "POST", ["alerts", _, "test"]:
                self.channels[0]["last_error"] = "The address answered with error 404"
                return 422, {"detail": "The address answered with error 404."}
        self.unexpected.append(f"{method} {'/'.join(parts)}")
        return 400, {"detail": "Unexpected fixture request"}


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    checks, errors = [], []
    state = Workspace()

    def passed(name):
        checks.append(name)
        print("PASS", name, flush=True)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(
            viewport={"width": 1280, "height": 900}, reduced_motion="reduce"
        )
        await context.route("**/api/**", state.answer)
        page = await context.new_page()
        page.set_default_timeout(10_000)
        page.on("pageerror", lambda error: errors.append(str(error)))

        def button(name, scope=page):
            return scope.get_by_role("button", name=name, exact=True)

        async def fits(name):
            for width in (1280, 390, 320):
                await page.set_viewport_size({"width": width, "height": 800})
                sizes = await page.evaluate(
                    "[document.documentElement.scrollWidth - innerWidth, "
                    "...[...document.querySelectorAll('dialog')].map("
                    "n => n.scrollWidth - n.clientWidth)]"
                )
                assert all(extra <= 0 for extra in sizes), (name, width, sizes)
                await page.screenshot(path=OUT / f"{name}-{width}.png", full_page=True)
            await page.set_viewport_size({"width": 1280, "height": 900})

        state.waiting = [request("one"), request("two", title="Move order 1050 to completed")]
        await page.goto(BASE + "/#approvals/two")
        cards = page.locator(".request")
        await expect(cards).to_have_count(2)
        await expect(page.locator(".shell-side .count-waiting")).to_have_text("2 waiting")
        # A link from an alert goes straight to its request.
        await expect(page.locator("#approval-two")).to_be_focused()
        first = page.locator("#approval-one")
        await expect(first).to_contain_text("Morgan Lee asked through Claude Desktop on Tea & Co")
        await expect(first).to_contain_text("23 hours left")
        await expect(first.locator("del")).to_contain_text("0.00")
        await expect(first.locator("ins").first).to_contain_text("330.00")
        await expect(first).to_contain_text("This cannot be undone.")
        await expect(first).to_contain_text("Asks because of “Large refunds”.")
        await fits("approvals")
        passed("A request shows who asked, what changes, and why it waits")

        await button("Approve", first).click()
        await expect(page.get_by_text("Refunded 330.00 INR on order 1042 and")).to_be_visible()
        await expect(cards).to_have_count(1)
        assert state.sent[-1] == ("POST", "/approvals/one/approve", {"version": "v-one"})
        await expect(page.locator(".shell-side .count-waiting")).to_have_text("1 waiting")
        await expect(page.locator(".decided tbody tr")).to_contain_text("decided by Asha Rao")
        passed("Approving sends the version that was on screen and reports the result")

        # The request changes on the server while this page still shows the old one.
        state.waiting[0]["version"] = "newer"
        await button("Approve", cards.first).click()
        await expect(page.get_by_role("alert")).to_contain_text("Review it again")
        await expect(cards).to_have_count(1)
        await button("Turn down", cards.first).click()
        dialog = page.get_by_role("dialog", name="Turn this down?")
        await dialog.get_by_label("Reason (optional)").fill("Wrong order")
        await button("Turn down", dialog).click()
        await expect(cards).to_have_count(0)
        assert state.sent[-1][2] == {"reason": "Wrong order"}
        await expect(page.get_by_text("Nothing is waiting for you")).to_be_visible()
        await expect(page.locator(".decided")).to_contain_text("Reason: Wrong order")
        passed("Changed requests need another look, and a refusal can say why")

        state.outcome = "unclear"
        state.waiting = [
            request("three"),
            request("four", own=True, second_person=True, can_approve=False),
        ]
        await expect(cards).to_have_count(2)
        own = page.locator("#approval-four")
        await expect(own).to_contain_text("Someone else has to approve it.")
        await expect(button("Approve", own)).to_have_count(0)
        await button("Approve", page.locator("#approval-three")).click()
        await expect(page.get_by_role("alert")).to_contain_text("may have gone through")
        await expect(page.get_by_text("Outcome unknown")).to_be_visible()
        await button("Take back", own).click()
        await expect(cards).to_have_count(0)
        passed("New requests appear by themselves, and an unclear result is not called a success")

        await page.goto(BASE + "/#rules")
        await expect(page.get_by_text("There are no rules yet, so every change")).to_be_visible()
        await button("Add rule").click()
        form = page.get_by_role("dialog", name="Add a rule")
        await form.get_by_label("Name", exact=True).fill("Small refunds")
        await form.get_by_label("What should happen").select_option("allow")
        await form.get_by_role("combobox", name=re.compile("^Where")).select_option("some")
        await form.get_by_label("Tea & Co", exact=True).check()
        await form.get_by_role("combobox", name=re.compile(r"^For\b")).select_option("some")
        await form.get_by_label("refund_order", exact=True).check()
        await form.get_by_label("Used by").select_option("only")
        await form.get_by_label("Morgan Lee").check()
        await form.get_by_label("Amount of one change").fill("500")
        await form.get_by_label("Times in one day").fill("10")
        await expect(form.locator(".rule-sentence")).to_have_text(
            "Allow refund_order on Tea & Co by Morgan Lee, up to 500 INR and up to 10 a day."
        )
        state.trial["examples"] = [
            {
                "timestamp": moment(-30),
                "user_name": "Morgan Lee",
                "tool": "refund_order",
                "amount": "120",
                "currency": "INR",
                "percent": "10",
                "effect": "ask",
            }
        ]
        await button("Try on the last 30 days", form).click()
        await expect(form.get_by_text("It would have allowed 2 of 12 past calls.")).to_be_visible()
        await expect(form.get_by_text("Another rule asks")).to_be_visible()
        assert state.rules == [], "Trying a rule must not save it"
        await fits("rule-form")
        await form.get_by_label("Amount of one change").fill("600")
        # An old result says nothing about a changed rule.
        await expect(form.locator(".rule-trial")).to_have_count(0)
        await button("Save rule", form).click()
        await expect(form).to_have_count(0)
        saved = copy.deepcopy(state.rules[0])
        assert saved["people"] == {"who": "only", "ids": ["2"]} and saved["currency"] == "INR"
        assert (saved["amount"], saved["daily_calls"], saved["percent"]) == ("600", 10, None)
        assert saved["connections"] == ["tea"] and saved["tools"] == ["refund_order"]
        passed("A rule reads as a sentence and can be tried before it is saved")

        await button("Edit Small refunds").click()
        form = page.get_by_role("dialog", name="Edit rule")
        await form.get_by_label("What should happen").select_option("ask")
        await form.get_by_label("Someone else has to approve").check()
        await form.get_by_label("Tea & Co", exact=True).uncheck()
        await button("Save rule", form).click()
        # An empty choice would silently mean every connection.
        await expect(form.get_by_role("alert")).to_contain_text("Choose at least one connection")
        await form.get_by_role("combobox", name=re.compile("^Where")).select_option("all")
        await button("Save rule", form).click()
        await expect(page.locator(".rule-list")).to_contain_text(
            "Ask before refund_order by Morgan Lee, above 600 INR and above 10 a day. "
            "A second person has to approve."
        )
        await page.get_by_role("switch", name="Use Small refunds").click()
        await expect(page.get_by_role("switch", name="Use Small refunds")).to_have_attribute(
            "aria-checked", "false"
        )
        assert state.rules[0]["enabled"] is False
        await page.get_by_label("When no rule covers a change").select_option("allow")
        await expect(page.get_by_label("When no rule covers a change")).to_have_value("allow")
        assert state.default == "allow"
        passed("Rules can be changed, paused and given a default")

        await fits("rules")
        await page.goto(BASE + "/#settings")
        await button("Add alert").click()
        form = page.get_by_role("dialog", name="Add an alert")
        await form.get_by_label("Send to").select_option("email")
        await expect(form.get_by_text("Email needs a mail server first.")).to_be_visible()
        await form.get_by_label("Send to").select_option("webhook")
        await form.get_by_label("Address", exact=True).fill("https://hooks.example.com/x/secret")
        await button("Add alert", form).click()
        secret = page.get_by_role("dialog", name="Signing secret")
        await expect(secret).to_contain_text("reeve_wh_fixture")
        await button("Done", secret).click()
        assert "reeve_wh_fixture" not in await page.content()
        assert "x/secret" not in await page.content()
        await button("Send test").click()
        await expect(page.get_by_role("alert")).to_contain_text("error 404")
        await expect(page.locator(".alert-error")).to_contain_text("error 404")
        await fits("settings")
        passed("An alert shows its secret once and says when it does not work")

        state.role = "member"
        await page.goto(BASE + "/#rules")
        await page.reload()
        await expect(page.locator(".rule-list")).to_contain_text("Ask before refund_order")
        for name in ("Add rule", "Edit Small refunds", "Add alert"):
            await expect(button(name)).to_have_count(0)
        await expect(page.get_by_label("When no rule covers a change")).to_be_disabled()
        state.waiting = [request("five", own=True, can_approve=False)]
        await page.goto(BASE + "/#approvals")
        await expect(cards).to_contain_text("You asked through")
        await expect(button("Approve")).to_have_count(0)
        await expect(button("Take back")).to_be_visible()
        passed("Members see the rules and their own requests, and cannot approve")
        await browser.close()

    report = {"checks": checks, "errors": errors, "unexpected": state.unexpected}
    (OUT / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    assert not errors and not state.unexpected, report


if __name__ == "__main__":
    asyncio.run(main())
