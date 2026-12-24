"""Exercise Activity metrics with isolated browser fixtures and no live backend.

Run a dashboard dev server, then REEVE_URL=http://127.0.0.1:5175
uv run python -m tests.browser_observability. All API calls are intercepted.
"""

import asyncio
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import async_playwright, expect

from tests.console_fixtures import OVERVIEW
from tests.deployed_config import console_url, output_path

ROOT = Path(__file__).resolve().parents[1]
BASE = console_url("http://127.0.0.1:5175")
OUT = output_path(ROOT, "observability")
OUTCOMES = [
    "success",
    "tool_error",
    "error",
    "timeout",
    "pending",
    "denied",
    "invalid_arguments",
    "cancelled",
    "other",
]


def metrics(**overrides):
    return {
        "calls": 0,
        "completed_calls": 0,
        "failed_calls": 0,
        "failure_rate": None,
        "latency_samples": 0,
        "p50_latency_ms": None,
        "p95_latency_ms": None,
        "outcomes": dict.fromkeys(OUTCOMES, 0),
        **overrides,
    }


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    report = {"complete": False, "base": BASE, "scope": "fixture-observability", "checks": []}
    role = "admin"
    mode = "populated"
    summary_requests = []
    history_requests = []
    errors = []
    unexpected = []
    long_name = "Warehouse " + "connection" * 12
    completed = metrics(
        calls=14,
        completed_calls=10,
        failed_calls=3,
        failure_rate=0.3,
        latency_samples=10,
        p50_latency_ms=125.5,
        p95_latency_ms=982.2,
        outcomes={
            "success": 7,
            "tool_error": 1,
            "error": 1,
            "timeout": 1,
            "pending": 1,
            "denied": 1,
            "invalid_arguments": 1,
            "cancelled": 1,
            "other": 0,
        },
    )
    blocked = metrics(calls=2, outcomes={**dict.fromkeys(OUTCOMES, 0), "denied": 2})
    row = {
        "id": "fixture",
        "user_id": "reviewer",
        "user_name": "Reviewer",
        "user_email": "reviewer@example.test",
        "server_name": "Inventory",
        "tool_name": "lookup_inventory",
        "timestamp": "2026-10-20T08:00:00Z",
        "duration_ms": 126,
        "outcome": "success",
        "request_id": "fixture-request-id",
        "tool": "lookup_inventory",
        "client": "Claude",
    }

    async def api_fixture(route):
        parsed = urlsplit(route.request.url)
        params = parse_qs(parsed.query)
        if parsed.path == "/api/auth/me":
            body = {
                "user": {
                    "id": "reviewer",
                    "name": "Reviewer",
                    "email": "reviewer@example.test",
                    "role": role,
                },
                "csrf_token": "fixture",
            }
        elif parsed.path == "/api/health":
            body = {
                "status": "ok",
                "chat_configured": False,
                "store_url": "http://store.localhost:8080",
                "gateway_url": "http://reeve.localhost:8080/mcp",
            }
        elif parsed.path == "/api/overview":
            body = OVERVIEW
        elif parsed.path == "/api/approvals":
            body = {"items": [], "total": 0}
        elif parsed.path == "/api/servers":
            body = [
                {
                    "id": "inventory",
                    "name": "Inventory",
                    "slug": "inventory",
                    "url": "https://example.test/mcp",
                    "enabled": True,
                    "status": "healthy",
                    "tools": [],
                },
                {
                    "id": "blocked",
                    "name": long_name,
                    "slug": "blocked",
                    "url": "https://example.test/mcp",
                    "enabled": True,
                    "status": "healthy",
                    "tools": [],
                },
            ]
        elif parsed.path == "/api/members":
            body = [
                {
                    "id": "reviewer",
                    "name": "Reviewer",
                    "email": "reviewer@example.test",
                    "role": "member",
                    "active": True,
                    "created_at": "2026-10-01T00:00:00Z",
                }
            ]
        elif parsed.path == "/api/audit/summary":
            summary_requests.append(params)
            if mode == "error":
                await route.fulfill(status=503, json={"detail": "Summary temporarily unavailable"})
                return
            empty = mode == "empty" or params.get("window") == ["1h"]
            totals = (
                metrics()
                if empty
                else {
                    **completed,
                    "calls": 16,
                    "outcomes": {**completed["outcomes"], "denied": 3},
                }
            )
            body = {
                "window": params.get("window", ["24h"])[0],
                "from": "2026-10-19T09:00:00Z",
                "to": "2026-10-20T09:00:00Z",
                "scope": "self" if role == "member" else "team",
                "user_id": "reviewer"
                if role == "member"
                else params.get("user_id", [None])[0],
                "server_id": params.get("server_id", [None])[0],
                "totals": totals,
                "servers": []
                if empty
                else [
                    {
                        "server_id": "inventory",
                        "server_name": "Inventory",
                        "server_deleted": False,
                        **completed,
                    },
                    {
                        "server_id": "blocked",
                        "server_name": long_name,
                        "server_deleted": True,
                        **blocked,
                    },
                ],
            }
        elif parsed.path == "/api/audit":
            history_requests.append(params)
            if params.get("outcome") == ["error"]:
                body = {"items": [], "total": 0}
            else:
                item = {**row, "outcome": "pending", "duration_ms": 0} if mode == "pending" else row
                body = {"items": [item], "total": 1}
        else:
            unexpected.append(parsed.path)
            await route.fulfill(status=404, json={"detail": "Unexpected fixture request"})
            return
        await route.fulfill(json=body)

    def check(label):
        report["checks"].append(label)
        print("PASS", label, flush=True)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(
            viewport={"width": 1440, "height": 1100}, reduced_motion="reduce"
        )
        page = await context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        await page.route("**/api/**", api_fixture)
        try:
            # Bookmarks from before the new console still lead here.
            await page.goto(BASE + "/#audit")
            await expect(page.get_by_role("heading", name="Activity", exact=True)).to_be_visible()
            numbers = page.get_by_role("region", name="Speed and failures", exact=True)
            figures = numbers.locator(".speed dd")
            calls = page.locator(".activity-list")
            details = page.get_by_role("button", name="Details of Lookup inventory")
            connection = page.get_by_role("combobox", name="Connection", exact=True)
            person = page.get_by_role("combobox", name="Person", exact=True)
            outcome = page.get_by_role("combobox", name="Outcome", exact=True)
            await expect(figures).to_have_text(
                [
                    "16",
                    "30%3 of 10 that ran",
                    "125.5 msHalf were faster",
                    "982.2 ms19 of 20 were faster",
                ]
            )
            blocked_row = numbers.get_by_role("row").filter(has_text=long_name)
            await expect(blocked_row.get_by_text("No data", exact=True)).to_have_count(3)
            await expect(blocked_row.get_by_text("Removed", exact=True)).to_be_visible()
            check("The numbers count what ran, and invent none where nothing ran")

            await expect(calls).to_contain_text("Reviewer through Claude on Inventory")
            await details.click()
            dialog = page.get_by_role("dialog", name="Lookup inventory")
            await expect(dialog).to_contain_text("fixture-request-id")
            await expect(dialog).to_contain_text("lookup_inventory")
            await expect(dialog).to_contain_text("126 ms")
            await page.get_by_role("button", name="Close dialog").click()
            check("A call says who made it and through what, and keeps its request ID")

            for width in [1440, 768, 390, 320]:
                await page.set_viewport_size({"width": width, "height": 1100})
                await page.evaluate("document.fonts.ready")
                geometry = await page.evaluate(
                    "() => ({viewport: innerWidth, content: document.documentElement.scrollWidth})"
                )
                assert geometry["content"] <= width, geometry
                await expect(
                    page.get_by_role("button", name="24 hours", exact=True)
                ).to_be_visible()
                if width in [1440, 320]:
                    await page.screenshot(path=str(OUT / f"activity-{width}.png"), full_page=True)
            check("Activity fits 320, 390, 768 and 1440 pixels with long connection names")

            await page.set_viewport_size({"width": 1440, "height": 1100})
            before_summary = len(summary_requests)
            await outcome.select_option("error")
            await expect(page.get_by_text("Nothing matches", exact=True)).to_be_visible()
            assert len(summary_requests) == before_summary
            await expect(figures.nth(1)).to_contain_text("30%")
            await outcome.select_option("")
            await expect(details).to_be_visible()
            await page.get_by_role("combobox", name="Kind", exact=True).select_option("true")
            await expect(details).to_be_visible()
            assert history_requests[-1]["changes"] == ["true"]
            assert len(summary_requests) == before_summary
            await page.get_by_role("combobox", name="Kind", exact=True).select_option("")
            check("Filters of the list leave the numbers alone")

            async with page.expect_response(lambda r: "/api/audit/summary?" in r.url):
                await connection.select_option("inventory")
            await expect(figures.first).to_be_visible()
            assert summary_requests[-1]["server_id"] == ["inventory"]
            assert history_requests[-1]["server_id"] == ["inventory"]
            async with page.expect_response(lambda r: "/api/audit/summary?" in r.url):
                await person.select_option("reviewer")
            await expect(figures.first).to_be_visible()
            assert history_requests[-1]["user_id"] == ["reviewer"]
            await page.get_by_role("button", name="7 days", exact=True).click()
            await expect(numbers.get_by_text("Last 7 days, up to")).to_be_visible()
            assert summary_requests[-1] == {
                "window": ["7d"],
                "server_id": ["inventory"],
                "user_id": ["reviewer"],
            }
            await page.get_by_role("button", name="Clear filters", exact=True).click()
            await expect(figures.first).to_be_visible()
            assert "server_id" not in summary_requests[-1]
            check("The connection and the person apply to the list and to the numbers")

            await page.get_by_role("button", name="1 hour", exact=True).click()
            await expect(numbers.get_by_text("No calls in this period")).to_be_visible()
            await expect(figures).to_have_count(0)
            await expect(details).to_be_visible()
            check("A period without calls shows no numbers and leaves the list alone")
            assert all("window" not in query for query in history_requests)
            assert all("outcome" not in query for query in summary_requests)

            await page.get_by_role("button", name="24 hours", exact=True).click()
            await expect(figures.first).to_be_visible()
            mode = "error"
            await page.get_by_role("button", name="Refresh", exact=True).click()
            await expect(numbers.get_by_role("alert")).to_contain_text(
                "Summary temporarily unavailable"
            )
            await expect(figures).to_have_count(0)
            await expect(details).to_be_visible()
            mode = "populated"
            await numbers.get_by_role("button", name="Try again", exact=True).click()
            await expect(figures.first).to_be_visible()
            check("A failed refresh hides old numbers, keeps the list and recovers")

            mode = "pending"
            await page.get_by_role("button", name="Refresh", exact=True).click()
            await expect(calls).to_contain_text("In progress")
            await details.click()
            await expect(dialog).to_contain_text("Still running")
            await expect(dialog).not_to_contain_text("0 ms")
            await page.get_by_role("button", name="Close dialog").click()
            check("A call that still runs has no invented duration")

            mode = "populated"
            role = "member"
            await page.reload()
            await expect(page.get_by_text("Every call AI clients made for you")).to_be_visible()
            await expect(person).to_have_count(0)
            check("Members see their own calls and no filter for people")
            assert not errors, errors
            assert not unexpected, unexpected
            report["complete"] = True
        finally:
            report["page_errors"] = errors
            report["unexpected_requests"] = unexpected
            (OUT / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
            await context.close()
            await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
