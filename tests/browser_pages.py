"""Every page of the console, in both themes and three sizes, checked with axe-core.

All answers are made up in the browser. Run with
REEVE_URL=http://127.0.0.1:5175 uv run python -m tests.browser_pages.
"""

import asyncio
import json
from pathlib import Path

from playwright.async_api import async_playwright, expect

from tests.console_sample import answering
from tests.deployed_config import console_url, output_path

ROOT = Path(__file__).resolve().parents[1]
BASE = console_url("http://127.0.0.1:5175")
OUT = output_path(ROOT, "pages")
AXE = (ROOT / "dashboard/node_modules/axe-core/axe.min.js").read_text("utf-8")
STANDARD = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"]
SIZES = {"desktop": (1280, 860), "tablet": (820, 1000), "phone": (360, 740)}
AT_ONCE = 4


async def ask(page):
    await page.get_by_label("Message the Reeve assistant").fill("What came in today?")
    await page.get_by_role("button", name="Send message").click()
    await page.get_by_role("heading", name="Review this action").wait_for()
    await page.locator(".tool-call summary").first.click()


async def open_tools(page):
    await page.locator(".connection-tools > summary").first.click()
    await page.get_by_label("Permission for get_order").first.select_option("write")
    await page.locator(".schema-details summary").first.click()


def click(name):
    async def step(page):
        await page.get_by_role("button", name=name, exact=True).first.click()
        await page.get_by_role("dialog").wait_for()

    return step


async def open_menu(page):
    phone = page.get_by_role("button", name="More", exact=True)
    wide = page.get_by_role("button", name="Account menu")
    await (phone if await phone.is_visible() else wide).click()
    await expect(page.get_by_role("button", name="Sign out")).to_be_visible()


async def open_request(page):
    await page.locator(".request-exact summary").first.click()


PAGES = {
    "overview": ("/", {}, None),
    "overview-menu": ("/", {}, open_menu),
    "overview-new": ("/", {"fresh": True}, None),
    "overview-member": ("/", {"role": "member"}, None),
    "approvals": ("/#approvals/request-2", {}, open_request),
    "approvals-refuse": ("/#approvals", {}, click("Turn down")),
    "approvals-none": ("/#approvals", {"fresh": True}, None),
    "activity": ("/#activity", {}, None),
    "activity-details": ("/#activity", {}, click("Details of Refund 9,800.00 INR on order 1021")),
    "assistant": ("/#assistant", {}, None),
    "assistant-answer": ("/#assistant", {}, ask),
    "stores": ("/#stores", {}, open_tools),
    "stores-connect": ("/#stores", {}, click("Connect a store")),
    "stores-server": ("/#stores", {}, click("Add MCP server")),
    "stores-new": ("/#stores", {"fresh": True}, None),
    "stores-member": ("/#stores", {"role": "member"}, None),
    "clients": ("/#clients", {}, None),
    "clients-key": ("/#clients", {}, click("Create key")),
    "clients-end": ("/#clients", {}, click("Disconnect Claude")),
    "rules": ("/#rules", {}, None),
    "rules-edit": ("/#rules", {}, click("Edit Small refunds")),
    "people": ("/#people", {}, None),
    "people-invite": ("/#people", {}, click("Invite someone")),
    "settings": ("/#settings", {}, None),
    "settings-password": ("/#settings", {}, click("Change password")),
    "sign-in": ("/", {"signed_in": False}, None),
    "setup": ("/setup", {"signed_in": False, "setup": True}, None),
    "join": ("/invite/sample", {"signed_in": False}, None),
    "connect": ("/connect/sample", {}, None),
    "connect-unknown": ("/connect/unknown", {}, None),
    "connect-problem": ("/connect/invalid", {"signed_in": False}, None),
}
# Things that a finger has to hit, apart from links inside a sentence.
SMALL_TARGETS = """
[...document.querySelectorAll('button, select, input, summary, a.button, a.tab')].flatMap(node => {
  const box = (node.closest('label') ?? node).getBoundingClientRect();
  if (!node.checkVisibility() || !box.width || node.closest('.sr-only')) return [];
  return box.height < 24 || box.width < 24
    ? [`${node.tagName} "${node.innerText || node.ariaLabel}" ${box.width}x${box.height}`] : [];
})
"""


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    problems, turn = [], asyncio.Semaphore(AT_ONCE)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()

        async def visit(name, theme, size):
            path, situation, step = PAGES[name]
            route, unexpected = answering(**situation)
            where, errors = f"{name} {theme} {size}", []
            width, height = SIZES[size]
            async with turn:
                context = await browser.new_context(
                    viewport={"width": width, "height": height},
                    color_scheme=theme,
                    reduced_motion="reduce",
                )
                try:
                    await context.route("**/api/**", route)
                    page = await context.new_page()
                    page.set_default_timeout(15_000)
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    await page.goto(BASE + path)
                    await page.get_by_role("heading", level=1).first.wait_for()
                    await page.wait_for_load_state("networkidle")
                    if step:
                        await step(page)
                    await page.evaluate("document.fonts.ready")
                    sideways = await page.evaluate(
                        "document.documentElement.scrollWidth - innerWidth"
                    )
                    if sideways > 0:
                        errors.append(f"scrolls sideways by {sideways}px")
                    errors += await page.evaluate(SMALL_TARGETS)
                    await page.evaluate(AXE)
                    result = await page.evaluate(
                        "tags => axe.run(document, {runOnly: tags, resultTypes: ['violations']})",
                        STANDARD,
                    )
                    for violation in result["violations"]:
                        for node in violation["nodes"][:3]:
                            errors.append(
                                f"{violation['id']}: {node['target']} "
                                f"{node['failureSummary'].splitlines()[-1].strip()}"
                            )
                    await page.screenshot(path=OUT / f"{name}-{theme}-{size}.png")
                    errors += unexpected
                except Exception as error:
                    errors.append(str(error).splitlines()[0])
                finally:
                    await context.close()
            problems.extend(f"{where}: {error}" for error in errors)

        await asyncio.gather(
            *(
                visit(name, theme, size)
                for name in PAGES
                for theme in ("light", "dark")
                for size in SIZES
            )
        )
        if not problems:
            print(f"PASS {len(PAGES)} pages in both themes and three sizes", flush=True)

        # A chosen theme is there before the page is drawn, and stays.
        route, _ = answering()
        context = await browser.new_context(color_scheme="light")
        await context.route("**/api/**", route)
        page = await context.new_page()
        await page.goto(BASE + "/#settings")
        canvas = "getComputedStyle(document.body).backgroundColor"
        light = await page.evaluate(canvas)
        # The control itself is hidden and its label is what people click.
        await page.locator("main").get_by_text("Dark", exact=True).click()
        dark = await page.evaluate(canvas)
        await context.add_init_script(
            "addEventListener('DOMContentLoaded', () => "
            "window.firstTheme = document.documentElement.dataset.theme)"
        )
        await page.reload()
        await page.get_by_role("heading", name="Settings").wait_for()
        assert await page.evaluate("window.firstTheme") == "dark"
        assert light != dark and await page.evaluate(canvas) == dark
        other = await context.new_page()
        await other.goto(BASE + "/#settings")
        await other.locator("main").get_by_text("Device", exact=True).click()
        await page.wait_for_function("!document.documentElement.dataset.theme")
        assert await page.evaluate(canvas) == light
        print("PASS a chosen theme never flashes, lasts, and reaches other tabs", flush=True)

        for old, heading in {
            "chat": "Assistant",
            "connections": "Stores",
            "team": "People",
            "audit": "Activity",
        }.items():
            await page.goto(BASE + f"/#{old}")
            await expect(page.get_by_role("heading", level=1)).to_have_text(heading)
        print("PASS earlier addresses lead to the new pages", flush=True)
        await browser.close()

    (OUT / "report.json").write_text(json.dumps(problems, indent=2), encoding="utf-8")
    assert not problems, f"{len(problems)} problems:\n" + "\n".join(problems[:60])


if __name__ == "__main__":
    asyncio.run(main())
