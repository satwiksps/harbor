"""Ask, wait, approve and refuse on a running installation, with the real sample store.

Start the stack with compose.sample-store.yaml and finish tests.install_journey first,
then run: uv run python -m tests.live_approvals

An MCP client plays the AI, and a signed-in session plays the person who decides.
"""

import asyncio
import json
import secrets

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from tests.deployed_config import console_url, credentials_path
from tests.live_store import ROOT, Store

BASE = console_url()


def passed(message):
    print("PASS", message, flush=True)


async def sign_in(http, email, password):
    response = await http.post("/api/auth/login", json={"email": email, "password": password})
    response.raise_for_status()
    http.headers["X-CSRF-Token"] = response.json()["csrf_token"]


async def ok(response):
    assert response.is_success, (response.status_code, response.text)
    return response.json()


async def invite(admin, http):
    """A new member, who is never the one approving."""
    email, password = f"asks-{secrets.token_hex(3)}@example.com", secrets.token_urlsafe(18)
    link = (await ok(await admin.post("/api/invites", json={"email": email})))["invite_url"]
    body = {"token": link.rsplit("/", 1)[1], "name": "Asks First", "password": password}
    http.headers["X-CSRF-Token"] = (
        await ok(await http.post("/api/auth/accept-invite", json=body))
    )["csrf_token"]
    return (await ok(await http.post("/api/keys", json={"name": "Approval checks"})))["key"]


async def main():
    credentials = json.loads(credentials_path(ROOT).read_text("utf-8"))
    async with (
        httpx2.AsyncClient(timeout=60) as direct,
        httpx2.AsyncClient(base_url=BASE, timeout=60) as admin,
        httpx2.AsyncClient(base_url=BASE, timeout=60) as member,
    ):
        store = Store(direct, credentials)
        await sign_in(admin, credentials["admin_email"], credentials["admin_password"])
        woo = next(s for s in await ok(await admin.get("/api/servers")) if s["slug"] == "woo")
        permissions = f"/api/servers/{woo['id']}/tools/permissions"
        before = {tool["name"]: tool["permission"] for tool in woo["tools"]}
        await ok(await admin.patch(permissions, json={"permissions": {"refund_order": "read"}}))
        default = (await ok(await admin.get("/api/rules")))["default"]
        await ok(await admin.put("/api/rules/default", json={"effect": "ask"}))
        rules = []
        try:
            key = await invite(admin, member)
            async with (
                httpx2.AsyncClient(
                    headers={"Authorization": f"Bearer {key}"}, timeout=60
                ) as transport,
                Client(streamable_http_client(f"{BASE}/mcp", http_client=transport)) as client,
            ):
                await check(client, admin, member, store, rules)
        finally:
            for rule in rules:
                await admin.delete(f"/api/rules/{rule}")
            await admin.put("/api/rules/default", json={"effect": default})
            await admin.patch(
                permissions, json={"permissions": {"refund_order": before["refund_order"]}}
            )


async def check(client, admin, member, store, rules):
    names = {tool.name for tool in (await client.list_tools()).tools}
    refund = next(name for name in names if name.startswith("woo__refund_order"))
    assert "reeve_check_approval" in names
    product = (await store.request("GET", "products?sku=REEVE-BOTTLE-01"))[0]
    order = (await store.order(product["id"], 1))["id"]

    async def refunds():
        return [item["amount"] for item in await store.request("GET", f"orders/{order}/refunds")]

    async def ask(amount, so_far):
        return await client.call_tool(
            refund,
            {
                "order_id": order,
                "amount": amount,
                "already_refunded": so_far,
                "send_money": False,
                "reason": "Scratched",
            },
        )

    first, second = await asyncio.gather(ask("150", "0"), ask("150", "0"))
    ticket = first.structured_content
    assert ticket["status"] == "waiting_for_approval" and not first.is_error
    assert second.structured_content["approval_id"] == ticket["approval_id"]
    assert await refunds() == []
    path = f"/api/approvals/{ticket['approval_id']}"
    seen = await ok(await admin.get(path))
    assert seen["requested_by"] == "Asks First" and seen["client"] == "Approval checks"
    assert (seen["changes"][0]["from"], seen["changes"][0]["to"]) == ("0.00", "150.00")
    passed("A refund waits, once, and the store has not changed")

    body = {"version": seen["version"]}
    assert (await member.post(f"{path}/approve", json=body)).status_code == 403
    with_key = await member.post(
        f"{path}/approve", json=body, headers={"X-CSRF-Token": "not-a-session"}
    )
    assert with_key.status_code == 403 and await refunds() == []
    passed("The person who asked cannot approve it")

    checking = asyncio.create_task(
        client.call_tool(
            "reeve_check_approval", {"approval_id": ticket["approval_id"], "wait_seconds": 25}
        )
    )
    await asyncio.sleep(1)
    answers = await asyncio.gather(*(admin.post(f"{path}/approve", json=body) for _ in range(3)))
    assert sorted(answer.status_code for answer in answers) == [200, 409, 409]
    result = await checking
    assert result.structured_content["refunded_total"] == "150.00"
    assert await refunds() == ["150.00"]
    passed("Approving three times at once refunds once, and the waiting client gets the result")

    turned_down = (await ask("20", "150")).structured_content
    path = f"/api/approvals/{turned_down['approval_id']}"
    await ok(await admin.post(f"{path}/reject", json={"reason": "Already compensated"}))
    result = await client.call_tool(
        "reeve_check_approval", {"approval_id": turned_down["approval_id"]}
    )
    assert "Already compensated" in result.content[0].text and await refunds() == ["150.00"]
    passed("A refusal reaches the client with its reason")

    stale = (await ask("30", "150")).structured_content
    seen = await ok(await admin.get(f"/api/approvals/{stale['approval_id']}"))
    await store.request("POST", f"orders/{order}/refunds", {"amount": "5.00", "api_refund": False})
    path = f"/api/approvals/{stale['approval_id']}/approve"
    answer = await ok(await admin.post(path, json={"version": seen["version"]}))
    assert answer["status"] == "failed" and "Read the order again" in answer["answer"]
    assert sorted(await refunds()) == ["150.00", "5.00"]
    passed("An approval does not go through when the order changed in WooCommerce meanwhile")

    for body in (
        {"name": "Small", "effect": "allow", "amount": "50", "currency": "INR"},
        {"name": "Never", "effect": "block", "amount": "500", "currency": "INR"},
    ):
        rules.append((await ok(await admin.post("/api/rules", json=body)))["id"])
    done, blocked = await ask("40", "155"), await ask("600", "195")
    assert done.structured_content["refunded_total"] == "195.00"
    assert blocked.is_error and 'rule "Never"' in blocked.content[0].text
    trial = {"rule": {"name": "Trial", "effect": "ask", "amount": "100", "currency": "INR"}}
    tried = await ok(await admin.post("/api/rules/try", json=trial))
    assert tried["matched"] >= 2 and tried["checked"] > tried["matched"]
    passed("Rules let a small refund through, stop a large one, and can be tried on the past")


if __name__ == "__main__":
    asyncio.run(main())
