"""Take the pictures of the console in the README, with the made-up shop of the tests.

Build the dashboard and start its preview first, as docs/development.md describes. Then:
REEVE_URL=http://127.0.0.1:5175 uv run python scripts/take-screenshots.py
"""

import asyncio
import os
import sys
from pathlib import Path

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.console_sample import answering  # noqa: E402

ADDRESS = os.getenv("REEVE_URL", "http://127.0.0.1:5175").rstrip("/")


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        for theme, name in (("light", "console.png"), ("dark", "console-dark.png")):
            page = await browser.new_page(
                viewport={"width": 1240, "height": 800},
                device_scale_factor=2,
                color_scheme=theme,
                locale="en-GB",
            )
            route, _ = answering()
            await page.route("**/api/**", route)
            await page.goto(ADDRESS)
            await page.get_by_role("region", name="Latest changes").wait_for()
            await page.evaluate("document.fonts.ready")
            await page.screenshot(path=ROOT / ".github/assets" / name)
            await page.close()
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
