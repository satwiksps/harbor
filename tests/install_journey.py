"""Install Reeve the way the README describes, then use it.

Start the stack first, then run: uv run python -m tests.install_journey
Add --sample-store when compose.sample-store.yaml is running too. That also saves
the credentials other live checks need under .secrets/. The setup link comes from
the container log, so this only works on a new installation.
"""

import argparse
import asyncio
import json
import os
import re
import secrets
import subprocess
from pathlib import Path

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from playwright.async_api import async_playwright, expect

from tests.deployed_config import credentials_path

BASE = os.getenv("REEVE_URL", "http://localhost:8080")
OUTPUT = Path(os.getenv("REEVE_TEST_OUTPUT_DIR", ".runtime/install-journey"))
FILES = ["-f", "compose.yaml"]


def compose(*arguments):
    return subprocess.run(
        ["docker", "compose", *FILES, *arguments], check=True, capture_output=True, text=True
    ).stdout


def setup_links():
    return re.findall(r"(http\S+/setup#[a-z2-7-]+)", compose("logs", "--no-log-prefix", "reeve"))


def save_credentials(password):
    """The sample store's own values are public; see compose.sample-store.yaml."""
    path = credentials_path(Path(__file__).resolve().parents[1])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "admin_email": "asha@example.com",
                "admin_password": password,
                **{
                    f"upstream_{kind}": "sample-store-connector-token"
                    for kind in ("woo", "policies", "shipping")
                },
                "woo_secret": "cs_sample0000000000000000000000000000000000",
                "wordpress_admin_user": "storekeeper",
                "wordpress_admin_password": "sample-store-only",
            }
        ),
        encoding="utf-8",
    )


def passed(message):
    print("PASS " + message)


async def finish_setup(page, link, password):
    await page.goto(BASE)
    await expect(page.get_by_role("heading", name="Create the administrator.")).to_be_visible()
    await page.get_by_label("Setup code").fill("wrong-code")
    await page.get_by_label("Your name").fill("Asha Rao")
    await page.get_by_label("Email address").fill("asha@example.com")
    await page.get_by_label("Create a password").fill(password)
    await page.get_by_role("button", name="Finish setup").click()
    await expect(page.get_by_text("That setup code is not right")).to_be_visible()
    await expect(page.get_by_label("Your name")).to_have_value("Asha Rao")
    passed("a wrong setup code is refused and keeps what was typed")

    await page.goto("about:blank")
    await page.goto(link)
    await expect(page.get_by_label("Setup code")).to_have_value(link.split("#")[1])
    await page.get_by_label("Your name").fill("Asha Rao")
    await page.get_by_label("Email address").fill("asha@example.com")
    await page.get_by_label("Create a password").fill(password)
    await page.screenshot(path=OUTPUT / "setup.png")
    await page.get_by_role("button", name="Finish setup").click()
    await expect(page.locator("main").get_by_role("heading", level=1)).to_be_visible()
    assert page.url == f"{BASE}/#connections", page.url
    await page.screenshot(path=OUTPUT / "connections.png")
    passed("the link from the log creates the administrator and opens Connections")


async def use_mcp_client(key, sample_store):
    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {key}"}, timeout=30) as http:
        async with Client(streamable_http_client(f"{BASE}/mcp", http_client=http)) as client:
            tools = {tool.name for tool in (await client.list_tools()).tools}
            if not sample_store:
                assert tools == set(), tools
                passed("an MCP client signs in with a personal key")
                return
            products = next(name for name in tools if name.startswith("woo__list_products"))
            result = await client.call_tool(products, {"search": "tote"})
            assert not result.is_error, result.content
            assert "Everyday canvas tote" in json.dumps(result.structured_content)
            passed("an MCP client reads products from the sample store")


async def main(sample_store):
    OUTPUT.mkdir(parents=True, exist_ok=True)
    links = setup_links()
    assert links, "No setup link in the log. This installation already has an administrator."
    password = secrets.token_urlsafe(18)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(viewport={"width": 1280, "height": 860})
        page = await context.new_page()
        page.set_default_timeout(10_000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        await finish_setup(page, links[-1], password)
        if sample_store:
            save_credentials(password)
            await expect(page.get_by_text("Connected", exact=True)).to_have_count(3, timeout=45_000)
            await page.screenshot(path=OUTPUT / "sample-connections.png")
            passed("the sample store, policies and shipping connect by themselves")

        async with httpx2.AsyncClient(base_url=BASE, timeout=20) as http:
            session = await http.post(
                "/api/auth/login", json={"email": "asha@example.com", "password": password}
            )
            http.headers["X-CSRF-Token"] = session.json()["csrf_token"]
            key = (await http.post("/api/keys", json={"name": "Install check"})).json()["key"]
            await use_mcp_client(key, sample_store)

            compose("restart", "reeve")
            for _ in range(60):
                try:
                    if (await http.get("/health/ready")).status_code == 200:
                        break
                except httpx2.TransportError:
                    pass
                await asyncio.sleep(1)
            assert (await http.get("/api/setup")).json() == {"required": False}
            assert len(setup_links()) == len(links), "Setup was offered again after a restart"
            assert (await http.get("/api/auth/me")).status_code == 200
        await use_mcp_client(key, sample_store)
        await page.reload()
        await expect(page.get_by_text("asha@example.com")).to_be_visible()
        passed("accounts, sessions, keys and credentials survive a restart")
        assert errors == [], errors
        await browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample-store", action="store_true")
    options = parser.parse_args()
    if options.sample_store:
        FILES += ["-f", "compose.sample-store.yaml"]
    asyncio.run(main(options.sample_store))
