"""Connecting and disconnecting AI clients in the console, against browser-local answers.

Nothing real is changed. Run with
REEVE_URL=http://127.0.0.1:5175 uv run python -m tests.browser_connect.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import async_playwright, expect

from tests.console_fixtures import OVERVIEW
from tests.deployed_config import console_url, output_path

BASE = console_url("http://127.0.0.1:5175")
OUT = output_path(Path(__file__).resolve().parents[1], "connect")
CLAUDE = {
    "client_name": "Claude",
    "verified_host": "claude.ai",
    "sends_to": "claude.ai",
    "local": False,
}
UNKNOWN = {
    "client_name": "Claude",
    "verified_host": None,
    "sends_to": "claude-login.example.net",
    "local": False,
}
EDITOR = {
    "client_name": "Visual Studio Code",
    "verified_host": "vscode.dev",
    "sends_to": "this computer",
    "local": True,
}
BACK = "https://client.example.test/callback?code=fixture"


def moment(days):
    return (datetime.now(UTC) + timedelta(days=days)).isoformat().replace("+00:00", "Z")


def access(number, name, **values):
    return {
        "id": number,
        "name": name,
        "prefix": "reeve_abc123",
        "user_id": "1",
        "created_at": moment(-2),
        "expires_at": moment(28),
        "last_used_at": moment(0),
        "revoked_at": None,
        "kind": "key",
        "read_only": False,
        **values,
    }


class Workspace:
    def __init__(self, role="admin", signed_in=True, app=CLAUDE, sign_in=True):
        self.role, self.signed_in, self.app, self.sign_in = role, signed_in, app, sign_in
        self.keys = [
            access("k1", "Night reports", read_only=True),
            access("a1", "Claude", kind="app", prefix=""),
            access("a2", "ChatGPT", kind="app", prefix="", read_only=True, user_id="2"),
        ]
        self.sent, self.unexpected = [], []

    @property
    def person(self):
        name = "Asha Rao" if self.role == "admin" else "Morgan Lee"
        return {
            "id": "1",
            "name": name,
            "email": name.split()[0].lower() + "@example.test",
            "role": self.role,
        }

    async def answer(self, route):
        path = urlsplit(route.request.url).path.removeprefix("/api")
        method = route.request.method
        if method != "GET":
            self.sent.append((method, path, route.request.post_data_json))
        status, body = self.result(method, path, route)
        await route.fulfill(status=status, json=body)

    def result(self, method, path, route):
        identity = {"user": self.person, "csrf_token": "fixture"}
        if path == "/auth/login":
            self.signed_in = True
            return 200, identity
        if path == "/setup":
            return 200, {"required": False}
        if path == "/health":
            return 200, {
                "status": "ok",
                "chat_configured": True,
                "store_url": "",
                "gateway_url": BASE + "/mcp",
                "app_sign_in": self.sign_in,
            }
        if not self.signed_in:
            return 401, {"detail": "Sign in to continue"}
        if path == "/auth/logout":
            self.signed_in = False
            return 200, {"ok": True}
        if path.startswith("/connect/"):
            if not self.app:
                return 404, {"detail": "This request has ended. Start again from your AI client."}
            return 200, {"redirect_url": BACK} if method == "POST" else self.app
        if method == "DELETE" and path.startswith("/keys/"):
            key = next(key for key in self.keys if path.endswith(key["id"]))
            key["revoked_at"] = moment(0)
            return 200, {"ok": True}
        if method == "POST" and path == "/keys":
            body = route.request.post_data_json
            key = access("k2", body["name"], read_only=body.get("read_only", False))
            self.keys.append(key)
            return 201, {"key": "reeve_fixture", "record": key}
        people = [
            {**self.person, "active": True, "created_at": moment(-90)},
            {
                "id": "2",
                "name": "Ravi Iyer",
                "email": "ravi@example.test",
                "role": "member",
                "active": True,
                "created_at": moment(-30),
            },
        ]
        known = {
            "/auth/me": identity,
            "/keys": self.keys,
            "/members": people,
            "/invites": [],
            "/servers": [],
            "/overview": OVERVIEW,
            "/approvals": {"items": [], "total": 0},
        }
        if path not in known:
            self.unexpected.append(path)
            return 404, {"detail": "Not found"}
        return 200, known[path]


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        problems = []

        async def open_page(path, workspace, width=1280, height=900):
            context = await browser.new_context(viewport={"width": width, "height": height})
            page = await context.new_page()
            page.set_default_timeout(8000)
            page.on("pageerror", lambda error: problems.append(str(error)))
            await context.route("**/api/**", workspace.answer)
            # Where the client waits for its answer.
            await context.route(
                "https://client.example.test/**",
                lambda route: route.fulfill(content_type="text/html", body="Back in the app"),
            )
            await page.goto(BASE + path)
            return page

        async def fits(page, name):
            wide = await page.evaluate("document.documentElement.scrollWidth - innerWidth")
            assert wide <= 0, f"{name} scrolls sideways by {wide}px"
            await page.screenshot(path=OUT / f"{name}.png", full_page=True)

        # Signing in first keeps the request, and the choice is sent as made.
        workspace = Workspace(signed_in=False)
        page = await open_page("/connect/request-1", workspace)
        await expect(page.get_by_text("An app wants to use your team's tools")).to_be_visible()
        await page.get_by_label("Email address").fill("asha@example.test")
        await page.get_by_label("Password").fill("a fixture password")
        await page.get_by_role("button", name="Sign in").click()
        await expect(page.get_by_role("heading", name="Connect Claude?")).to_be_visible()
        await expect(page.get_by_text("Confirmed by claude.ai")).to_be_visible()
        await expect(page.get_by_text("asha@example.test")).to_have_count(2)
        await expect(page.get_by_text("Only continue if")).to_have_count(0)
        await fits(page, "consent")
        await page.get_by_label("Only look things up").check()
        await page.get_by_role("button", name="Connect", exact=True).click()
        await page.wait_for_url(BACK)
        assert workspace.sent[-1] == (
            "POST",
            "/connect/request-1",
            {"approve": True, "read_only": True},
        )
        print("PASS sign in, choose and return to the client", flush=True)

        # An app that only claims a name is presented as such.
        workspace = Workspace(app=UNKNOWN)
        page = await open_page("/connect/request-2", workspace, 390, 844)
        await expect(page.get_by_text("Any app can choose this name")).to_be_visible()
        await expect(page.get_by_text("you trust claude-login.example.net")).to_be_visible()
        await fits(page, "consent-unconfirmed-phone")
        await page.get_by_role("button", name="Cancel").click()
        await page.wait_for_url(BACK)
        assert workspace.sent[-1][2] == {"approve": False, "read_only": False}
        print("PASS warn about unconfirmed apps, and decline", flush=True)

        # Members have no changes to give away. Programs on the computer get a warning too.
        workspace = Workspace(role="member", app=EDITOR)
        page = await open_page("/connect/request-3", workspace)
        await expect(page.get_by_text("in an app on this device")).to_be_visible()
        await expect(page.get_by_role("radio")).to_have_count(0)
        await fits(page, "consent-member")
        await page.get_by_role("button", name="Use another account").click()
        await expect(page.get_by_label("Email address")).to_be_visible()
        assert page.url.endswith("/connect/request-3")
        print("PASS members and switching accounts", flush=True)

        # Requests that ended or never made sense lead somewhere useful.
        page = await open_page("/connect/request-4", Workspace(app=None))
        await expect(page.get_by_text("Start again from your AI client")).to_be_visible()
        await expect(page.get_by_role("button", name="Connect", exact=True)).to_have_count(0)
        page = await open_page("/connect/invalid", Workspace(signed_in=False))
        await expect(page.get_by_text("add it again and sign in once more")).to_be_visible()
        await fits(page, "consent-problem")
        print("PASS ended and invalid requests", flush=True)

        # Apps are listed apart from keys and can be ended.
        for width in (1280, 390):
            workspace = Workspace()
            page = await open_page("/#clients", workspace, width)
            apps = page.get_by_role("region", name="Connected apps")
            await expect(apps.get_by_text("Claude", exact=True)).to_be_visible()
            await expect(apps.get_by_text("Ravi Iyer")).to_be_visible()
            await expect(apps.get_by_text("only looks things up")).to_have_count(1)
            await expect(apps.get_by_text("Night reports")).to_have_count(0)
            keys = page.get_by_role("region", name="Keys", exact=True)
            await expect(keys.get_by_text("Night reports")).to_be_visible()
            await expect(page.get_by_label("Address for AI clients")).to_have_value(BASE + "/mcp")
            await fits(page, f"apps-{width}")
        await page.get_by_role("button", name="Disconnect Claude").click()
        await page.get_by_role("dialog").get_by_role("button", name="Disconnect").click()
        await expect(page.get_by_text("Claude disconnected.")).to_be_visible()
        await expect(page.get_by_role("button", name="Disconnect Claude")).to_have_count(0)
        assert workspace.sent[-1][:2] == ("DELETE", "/keys/a1")
        print("PASS list and disconnect apps", flush=True)

        # Keys can be limited in the same way.
        await page.get_by_role("button", name="Create key").click()
        await page.get_by_role("dialog").get_by_label("Name", exact=True).fill("Weekly export")
        await page.get_by_label("Only look things up").check()
        await page.get_by_role("dialog").get_by_role("button", name="Create key").click()
        await expect(page.get_by_text("Copy your new key")).to_be_visible()
        assert workspace.sent[-1][2]["read_only"] is True
        print("PASS create a key that only looks things up", flush=True)

        # Without HTTPS nobody can sign in, so the page does not suggest it.
        workspace = Workspace(sign_in=False)
        workspace.keys = workspace.keys[:1]
        page = await open_page("/#clients", workspace)
        await expect(page.get_by_text("Night reports")).to_be_visible()
        await expect(page.get_by_role("heading", name="Connected apps")).to_have_count(0)
        await expect(page.get_by_text("Signing in from clients needs HTTPS.")).to_be_visible()
        assert not workspace.unexpected and not problems, (workspace.unexpected, problems)
        await browser.close()
    print("PASS nothing is offered that cannot work", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
