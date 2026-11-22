"""Answers and steps that several browser suites share."""

from playwright.async_api import expect

# A workspace in use, on a day when nothing needs attention.
OVERVIEW = {
    "days": [
        {"date": f"2026-12-{day}", "changes": 1, "lookups": day} for day in range(18, 25)
    ],
    "changes": 7,
    "lookups": 147,
    "blocked": 0,
    "turned_down": 0,
    "failed": 0,
    "recent": [],
    "setup": {"has_client": True, "has_rules": True, "has_team": True},
}


def signed_in_as(page):
    """The address in the account menu, which is there whether or not the menu is open."""
    return page.locator("#account-menu .menu-email")


async def sign_out(page):
    await page.get_by_role("button", name="Account menu").click()
    button = page.get_by_role("button", name="Sign out", exact=True)
    await expect(button).to_be_visible()
    await button.click()
    return button
