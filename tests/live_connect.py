"""Connect an MCP client by signing in on a running installation, in a real browser.

Start the stack with compose.sample-store.yaml and finish tests.install_journey first,
then run: uv run python -m tests.live_connect

The MCP library's client finds everything it needs from the address alone. A browser plays
the person, and the answer comes back to a port on this computer, as with a desktop app.
"""

import asyncio
import json
from contextlib import asynccontextmanager
from urllib.parse import parse_qs, urlsplit

import httpx2
from mcp import Client
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import AuthorizationCodeResult, OAuthClientMetadata
from playwright.async_api import async_playwright, expect

from tests.deployed_config import console_url, credentials_path, output_path
from tests.live_store import ROOT

BASE = console_url()
OUT = output_path(ROOT, "live-connect")


def passed(message):
    print("PASS", message, flush=True)


class DesktopApp:
    """An MCP client on this computer: it keeps tokens and listens for the browser."""

    def __init__(self, name, person):
        self.name, self.person = name, person
        self.tokens = self.client = None
        self.answer = asyncio.get_running_loop().create_future()

    async def get_tokens(self):
        return self.tokens

    async def set_tokens(self, tokens):
        self.tokens = tokens

    async def get_client_info(self):
        return self.client

    async def set_client_info(self, client):
        self.client = client

    async def listen(self, reader, writer):
        target = (await reader.readline()).split()[1].decode()
        while (await reader.readline()).strip():
            pass
        writer.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: 9\r\n\r\nAll done.")
        await writer.drain()
        writer.close()
        if target.startswith("/callback") and not self.answer.done():
            query = {key: value[0] for key, value in parse_qs(urlsplit(target).query).items()}
            self.answer.set_result(
                AuthorizationCodeResult(code=query["code"], state=query["state"], iss=query["iss"])
            )

    async def wait(self):
        return await asyncio.wait_for(self.answer, 30)

    @asynccontextmanager
    async def connect(self):
        server = await asyncio.start_server(self.listen, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        metadata = OAuthClientMetadata(
            client_name=self.name, redirect_uris=[f"http://127.0.0.1:{port}/callback"]
        )
        provider = OAuthClientProvider(BASE + "/mcp", metadata, self, self.person, self.wait)
        async with (
            server,
            httpx2.AsyncClient(auth=provider, timeout=60) as transport,
            Client(streamable_http_client(BASE + "/mcp", http_client=transport)) as client,
        ):
            yield client

    async def refresh(self, http):
        return await http.post(
            "/oauth/token",
            data={
                "grant_type": "refresh_token",
                "refresh_token": self.tokens.refresh_token,
                "client_id": self.client.client_id,
                "client_secret": self.client.client_secret or "",
            },
        )


async def listing(http, token):
    """Whether a token works, asked often enough to reach every copy."""
    answers = await asyncio.gather(
        *(
            http.post(
                "/mcp",
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/json, text/event-stream",
                },
            )
            for _ in range(6)
        )
    )
    return {answer.status_code for answer in answers}


async def main():
    credentials = json.loads(credentials_path(ROOT).read_text("utf-8"))
    OUT.mkdir(parents=True, exist_ok=True)
    async with (
        async_playwright() as playwright,
        httpx2.AsyncClient(base_url=BASE, timeout=60) as http,
    ):
        browser = await playwright.chromium.launch()
        page = await browser.new_page()
        page.set_default_timeout(20_000)
        try:
            await check(page, http, credentials)
        except BaseException:
            await page.screenshot(path=OUT / "failure.png", full_page=True)
            raise
        finally:
            await browser.close()


async def check(page, http, credentials):
    async def sign_in_and_agree(url):
        await page.goto(url)
        await page.get_by_label("Email address").fill(credentials["admin_email"])
        await page.get_by_label("Password").fill(credentials["admin_password"])
        await page.get_by_role("button", name="Sign in").click()
        await expect(page.get_by_role("heading", name="Connect Desk agent?")).to_be_visible()
        await expect(page.get_by_text("in an app on this device")).to_be_visible()
        await page.get_by_role("button", name="Connect", exact=True).click()
        await expect(page.get_by_text("All done.")).to_be_visible()

    async def agree_to_reading(url):
        # The browser is still signed in, so only the decision is left.
        await page.goto(url)
        await page.get_by_label("Only look things up").check()
        await page.get_by_role("button", name="Connect", exact=True).click()
        await expect(page.get_by_text("All done.")).to_be_visible()

    app = DesktopApp("Desk agent", sign_in_and_agree)
    async with app.connect() as client:
        names = {tool.name for tool in (await client.list_tools()).tools}
        find = next(name for name in names if name.startswith("woo__list_products"))
        result = await client.call_tool(find, {"search": "bottle"})
        assert not result.is_error and "REEVE-BOTTLE-01" in str(result.structured_content)
        assert any(name.startswith("woo__refund_order") for name in names)
    passed("A client connects with nothing but the address, and uses the store")

    reader = DesktopApp("Report agent", agree_to_reading)
    async with reader.connect() as client:
        limited = {tool.name for tool in (await client.list_tools()).tools}
    assert find in limited and limited < names
    assert not any(name.startswith("woo__refund_order") for name in limited)
    passed("A client limited to looking things up sees no tool that changes the store")

    first = app.tokens
    answers = await asyncio.gather(*(app.refresh(http) for _ in range(3)))
    assert [answer.status_code for answer in answers] == [200, 200, 200]
    renewed = answers[-1].json()["access_token"]
    assert renewed != first.access_token and await listing(http, renewed) == {200}
    passed("Tokens are renewed, also when several requests ask at once")

    await page.goto(BASE + "/#team")
    apps = page.get_by_role("region", name="Connected apps").first
    await expect(apps.get_by_text("Report agent")).to_be_visible()
    await page.screenshot(path=OUT / "apps.png", full_page=True)
    for name in ("Desk agent", "Report agent"):
        await apps.get_by_role("button", name=f"Disconnect {name}").first.click()
        await page.get_by_role("dialog").get_by_role("button", name="Disconnect").click()
        await expect(page.get_by_text(f"{name} disconnected.")).to_be_visible()
    for token in (first.access_token, renewed, reader.tokens.access_token):
        assert await listing(http, token) == {401}
    assert (await app.refresh(http)).status_code == 400
    passed("Disconnecting in the console ends every token at once, on every copy")


if __name__ == "__main__":
    asyncio.run(main())
