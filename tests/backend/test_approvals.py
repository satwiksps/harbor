"""Rules and approvals from an AI client's request to the store, and every way around them."""
# ruff: noqa: F811

import asyncio
import json
from contextlib import asynccontextmanager
from datetime import timedelta
from decimal import Decimal

import httpcore2
import pytest
from mcp import types
from sqlalchemy import select

from reeve.gateway import tool_alias
from reeve.models import Approval, Audit, Upstream, User, now
from tests.backend.test_backend import (  # noqa: F401
    allow_changes,
    environment,
    member_client,
    seed_upstream,
    use_client,
)
from tests.backend.test_catalog import connect_chat_to_gateway, connect_fake_upstream
from tests.backend.test_chat_resilience import answer, ask, provider_wire  # noqa: F401
from tests.backend.test_stores import connect, mcp_client, replace_store, tool
from tests.stores.shop import Shop, order, product, refusal

REFUND = {"order_id": 42, "amount": "100", "already_refunded": "0.00", "send_money": True}


def refunds(**answers):
    """A shop whose refunds become visible in the order, as in WooCommerce."""
    paid = []

    def pay(request):
        paid.append(request)
        return {"id": 90}

    return Shop(
        {
            "GET orders/42": lambda request: order(
                refunds=[{"id": 90, "total": "-100.00"}] if paid else []
            ),
            "GET payment_gateways/stripe": {"method_supports": ["refunds"]},
            "POST orders/42/refunds": pay,
            **answers,
        }
    )


async def waiting(http):
    return (await http.get("/api/approvals")).json()["items"]


async def approve(http, item):
    return await http.post(
        f"/api/approvals/{item['id']}/approve", json={"version": item["version"]}
    )


async def add_rule(http, effect, **values):
    response = await http.post("/api/rules", json={"name": effect, "effect": effect, **values})
    assert response.status_code == 201, response.text
    return response.json()


async def test_a_change_waits_until_a_person_approves_it(environment, monkeypatch):
    app, http = environment
    shop = replace_store(app, monkeypatch, refunds())
    await connect(http)
    async with mcp_client(app, http) as client:
        ticket = await client.call_tool(tool("refund_order"), REFUND)
        assert not ticket.is_error and "Nothing has changed yet" in ticket.content[0].text
        approval_id = ticket.structured_content["approval_id"]
        assert ticket.structured_content["review_url"].endswith(f"/#approvals/{approval_id}")
        assert shop.changes == []
        # Sending it again finds the same request instead of making a second one.
        again = await client.call_tool(tool("refund_order"), REFUND)
        assert again.structured_content["approval_id"] == approval_id
        check = {"approval_id": approval_id, "wait_seconds": 0}
        status = await client.call_tool("reeve_check_approval", check)
        assert status.structured_content["status"] == "waiting"

        (item,) = await waiting(http)
        assert item["title"] == "Refund 100.00 INR on order 1042"
        assert item["changes"][0] == {
            "label": "Refunded, of 1150.00 INR",
            "from": "0.00",
            "to": "100.00",
        }
        assert "cannot be undone" in item["notes"][0] and item["can_approve"]
        assert item["client"] == "external" and item["requested_by"] == "Administrator"

        approved = await approve(http, item)
        assert approved.status_code == 200, approved.text
        assert approved.json()["status"] == "done"
        assert approved.json()["answer"].startswith("Refunded 100.00 INR")
        assert len(shop.changes) == 1
        assert (await approve(http, item)).status_code == 409
        assert len(shop.changes) == 1

        result = await client.call_tool("reeve_check_approval", check)
        assert result.content[0].text == "Administrator approved this."
        assert result.structured_content["refund_id"] == 90
    assert await waiting(http) == []
    with app.state.db.session() as session:
        rows = session.scalars(select(Audit).order_by(Audit.timestamp)).all()
        assert [row.outcome for row in rows] == ["waiting", "waiting", "success"]
        assert rows[2].approved_by == "Administrator" and rows[2].approval_id == approval_id
        assert (rows[0].amount, rows[0].currency, rows[0].percent) == (
            100,
            "INR",
            Decimal("8.7"),
        )


async def test_checking_waits_for_the_answer(environment, monkeypatch):
    app, http = environment
    replace_store(app, monkeypatch, refunds())
    await connect(http)
    async with mcp_client(app, http) as client:
        ticket = await client.call_tool(tool("refund_order"), REFUND)
        checking = asyncio.create_task(
            client.call_tool(
                "reeve_check_approval",
                {"approval_id": ticket.structured_content["approval_id"], "wait_seconds": 25},
            )
        )
        await asyncio.sleep(0.3)
        (item,) = await waiting(http)
        rejected = await http.post(
            f"/api/approvals/{item['id']}/reject", json={"reason": "Too much"}
        )
        assert rejected.json()["status"] == "rejected"
        answered = await asyncio.wait_for(checking, 5)
    assert "turned this down" in answered.content[0].text
    assert "Too much" in answered.content[0].text


async def test_an_ai_client_cannot_approve_anything(environment, monkeypatch):
    app, http = environment
    shop = replace_store(app, monkeypatch, refunds())
    await connect(http)
    key = (await http.post("/api/keys", json={"name": "agent"})).json()["key"]
    async with mcp_client(app, http) as client:
        await client.call_tool(tool("refund_order"), REFUND)
        names = {item.name for item in (await client.list_tools()).tools}
        assert not any("approve" in name for name in names)
    (item,) = await waiting(http)
    cookies = dict(http.cookies)
    http.cookies.clear()
    with_key = await http.post(
        f"/api/approvals/{item['id']}/approve",
        json={"version": item["version"]},
        headers={"Authorization": f"Bearer {key}"},
    )
    assert with_key.status_code == 401
    for name, value in cookies.items():
        http.cookies.set(name, value)
    without_token = await http.post(
        f"/api/approvals/{item['id']}/approve",
        json={"version": item["version"]},
        headers={"X-CSRF-Token": "guess"},
    )
    assert without_token.status_code == 403 and shop.changes == []


async def test_members_ask_and_administrators_decide(environment, monkeypatch):
    app, http = environment
    shop = replace_store(app, monkeypatch, refunds())
    store = await connect(http)
    await http.patch(
        f"/api/servers/{store['id']}/tools/permissions",
        json={"permissions": {"refund_order": "read"}},
    )
    member, _ = await member_client(app, http)
    async with use_client(member), mcp_client(app, member) as client:
        ticket = await client.call_tool(tool("refund_order"), REFUND)
        (own,) = await waiting(member)
        assert own["own"] and not own["can_approve"]
        assert (await approve(member, own)).status_code == 403
        (item,) = await waiting(http)
        assert item["requested_by"] == "Member" and not item["own"]
        assert (await approve(http, item)).json()["status"] == "done"
        result = await client.call_tool(
            "reeve_check_approval", {"approval_id": ticket.structured_content["approval_id"]}
        )
        assert result.structured_content["refund_id"] == 90
        # Someone else's request is not theirs to see.
        async with mcp_client(app, http) as other:
            await other.call_tool(
                tool("add_order_note"), {"order_id": 42, "note": "Hi", "email_customer": False}
            )
        (theirs,) = await waiting(http)
        assert await waiting(member) == []
        assert (await member.get(f"/api/approvals/{theirs['id']}")).status_code == 404
        hidden = await client.call_tool("reeve_check_approval", {"approval_id": theirs["id"]})
        assert hidden.is_error and "not found" in hidden.content[0].text
    assert len(shop.changes) == 1
    with app.state.db.session() as session:
        run = session.scalar(select(Audit).where(Audit.approved_by.is_not(None)))
        # The call stays theirs. Approving it does not make it the approver's.
        assert run.user_name == "Member" and run.approved_by == "Administrator"


async def test_people_can_take_back_their_own_request(environment, monkeypatch):
    app, http = environment
    replace_store(app, monkeypatch, refunds())
    store = await connect(http)
    await http.patch(
        f"/api/servers/{store['id']}/tools/permissions",
        json={"permissions": {"refund_order": "read"}},
    )
    member, _ = await member_client(app, http)
    async with use_client(member), mcp_client(app, member) as client:
        await client.call_tool(tool("refund_order"), REFUND)
        (own,) = await waiting(member)
        response = await member.post(f"/api/approvals/{own['id']}/reject", json={})
        assert response.json()["decided_by"] == "Member"
        # Now it can be asked for again.
        again = await client.call_tool(tool("refund_order"), REFUND)
        assert again.structured_content["approval_id"] != own["id"]


async def test_a_second_person_can_be_required(environment, monkeypatch):
    app, http = environment
    shop = replace_store(app, monkeypatch, refunds())
    await connect(http)
    await add_rule(http, "ask", amount="50", currency="INR", second_person=True)
    async with mcp_client(app, http) as client:
        await client.call_tool(tool("refund_order"), REFUND)
    (item,) = await waiting(http)
    assert item["second_person"] and not item["can_approve"]
    refused = await approve(http, item)
    assert refused.status_code == 403 and "second person" in refused.json()["detail"]
    other, _ = await member_client(app, http)
    async with use_client(other):
        members = (await http.get("/api/members")).json()
        member_id = next(person["id"] for person in members if person["role"] == "member")
        await http.patch(f"/api/members/{member_id}", json={"role": "admin"})
        assert (await approve(other, item)).json()["status"] == "done"
    assert len(shop.changes) == 1


async def test_a_newer_rule_counts_for_older_requests(environment, monkeypatch):
    app, http = environment
    shop = replace_store(app, monkeypatch, refunds())
    await connect(http)
    async with mcp_client(app, http) as client:
        await client.call_tool(tool("refund_order"), REFUND)
    (item,) = await waiting(http)
    await add_rule(http, "ask", second_person=True)
    response = await approve(http, item)
    assert response.json()["status"] == "failed" and "second person" in response.json()["answer"]
    assert shop.changes == []


# Simultaneous calls need a database that allows more than one connection.
@pytest.mark.parametrize("environment", ["file"], indirect=True)
async def test_the_same_request_at_the_same_moment_waits_once(environment, monkeypatch):
    app, http = environment
    replace_store(app, monkeypatch, refunds())
    await connect(http)
    async with mcp_client(app, http) as client:
        tickets = await asyncio.gather(
            *(client.call_tool(tool("refund_order"), REFUND) for _ in range(6))
        )
    assert len({ticket.structured_content["approval_id"] for ticket in tickets}) == 1
    assert len(await waiting(http)) == 1


async def test_rules_allow_block_and_name_themselves(environment, monkeypatch):
    app, http = environment
    shop = replace_store(app, monkeypatch, refunds())
    await connect(http)
    await add_rule(http, "allow", tools=["refund_order"], amount="100", currency="INR")
    await add_rule(http, "block", name="No large refunds", amount="500", currency="INR")
    async with mcp_client(app, http) as client:
        blocked = await client.call_tool(tool("refund_order"), {**REFUND, "amount": "500.01"})
        assert blocked.is_error and 'rule "No large refunds"' in blocked.content[0].text
        asked = await client.call_tool(tool("refund_order"), {**REFUND, "amount": "100.01"})
        assert asked.structured_content["status"] == "waiting_for_approval"
        assert shop.changes == []
        allowed = await client.call_tool(tool("refund_order"), REFUND)
        assert allowed.structured_content["refund_id"] == 90
    with app.state.db.session() as session:
        rows = session.scalars(select(Audit).order_by(Audit.timestamp)).all()
        assert [(row.outcome, row.rule) for row in rows] == [
            ("denied", "No large refunds"),
            ("waiting", None),
            ("success", "allow"),
        ]


async def test_daily_limits_count_what_already_happened(environment, monkeypatch):
    app, http = environment
    stock = {"now": 100}

    def change(request):
        stock["now"] += json.loads(request.content)["inventory_delta"]
        return product(stock_quantity=stock["now"])

    answers = {
        "GET products/7": lambda request: product(stock_quantity=stock["now"]),
        "PUT products/7": change,
    }
    replace_store(app, monkeypatch, Shop(answers))
    await connect(http)
    await add_rule(http, "allow", tools=["update_stock"], daily_calls=2)
    outcomes = []
    async with mcp_client(app, http) as client:
        for quantity in (99, 98, 97):
            result = await client.call_tool(
                tool("update_stock"),
                {"product_id": 7, "quantity": quantity, "current_quantity": stock["now"]},
            )
            outcomes.append(result.structured_content.get("status") == "waiting_for_approval")
        assert outcomes == [False, False, True]
        # Yesterday's calls do not count.
        with app.state.db.session() as session:
            for row in session.scalars(select(Audit)):
                row.timestamp -= timedelta(days=2)
        result = await client.call_tool(
            tool("update_stock"), {"product_id": 7, "quantity": 96, "current_quantity": 98}
        )
        assert result.structured_content["stock_quantity"] == 96


async def test_impossible_requests_never_reach_a_person(environment, monkeypatch):
    app, http = environment
    replace_store(app, monkeypatch, refunds())
    await connect(http)
    async with mcp_client(app, http) as client:
        result = await client.call_tool(tool("refund_order"), {**REFUND, "amount": "9999"})
    assert result.is_error and "more than is left" in result.content[0].text
    assert await waiting(http) == []


async def test_a_change_under_review_has_to_be_looked_at_again(environment, monkeypatch):
    app, http = environment
    price = {"now": "300.00"}
    shop = Shop(
        {
            "GET products/7": lambda request: product(
                price=price["now"], regular_price=price["now"]
            ),
            "PUT products/7": product(regular_price="200.00"),
        }
    )
    replace_store(app, monkeypatch, shop)
    await connect(http)
    async with mcp_client(app, http) as client:
        await client.call_tool(tool("update_product"), {"product_id": 7, "regular_price": "200.00"})
    (item,) = await waiting(http)
    assert item["changes"] == [{"label": "Regular price", "from": "300.00", "to": "200.00"}]
    price["now"] = "900.00"
    moved = await approve(http, item)
    assert moved.status_code == 409 and "Review the new values" in moved.json()["detail"]
    assert shop.changes == []
    (updated,) = await waiting(http)
    assert updated["changes"][0]["from"] == "900.00" and updated["decided_by"] is None
    # The old page still shows 300, so approving from there is refused too.
    assert (await approve(http, item)).status_code == 409
    assert (await approve(http, updated)).json()["status"] == "done"
    assert len(shop.changes) == 1


@pytest.mark.parametrize("change", ["key", "account", "permission", "connection", "block"])
async def test_lost_access_stops_an_approved_request(environment, monkeypatch, change):
    app, http = environment
    shop = replace_store(app, monkeypatch, refunds())
    store = await connect(http)
    path = f"/api/servers/{store['id']}"
    await http.patch(f"{path}/tools/permissions", json={"permissions": {"refund_order": "read"}})
    member, user = await member_client(app, http)
    async with use_client(member), mcp_client(app, member) as client:
        await client.call_tool(tool("refund_order"), REFUND)
    (item,) = await waiting(http)
    if change == "key":
        (key,) = [k for k in (await http.get("/api/keys")).json() if k["user_id"] == user["id"]]
        await http.delete(f"/api/keys/{key['id']}")
    elif change == "account":
        await http.patch(f"/api/members/{user['id']}", json={"active": False})
    elif change == "permission":
        await http.patch(
            f"{path}/tools/permissions", json={"permissions": {"refund_order": "write"}}
        )
    elif change == "connection":
        await http.patch(f"/api/stores/{store['id']}", json={"name": "Renamed"})
    else:
        await add_rule(http, "block")
    response = await approve(http, item)
    assert response.status_code == 200 and response.json()["status"] == "failed", response.text
    assert shop.changes == []


async def test_unclear_results_are_not_reported_as_failures(environment, monkeypatch):
    app, http = environment

    def lost(request):
        raise httpcore2.ReadTimeout("")

    shop = replace_store(app, monkeypatch, refunds(**{"POST orders/42/refunds": lost}))
    await connect(http)
    async with mcp_client(app, http) as client:
        ticket = await client.call_tool(tool("refund_order"), REFUND)
        (item,) = await waiting(http)
        response = await approve(http, item)
        assert response.json()["status"] == "unclear"
        assert "may have gone through" in response.json()["answer"]
        result = await client.call_tool(
            "reeve_check_approval", {"approval_id": ticket.structured_content["approval_id"]}
        )
    assert result.is_error and "outcome is unknown" in result.content[0].text
    assert len(shop.changes) == 1


async def test_a_refusal_by_the_store_is_a_clear_failure(environment, monkeypatch):
    app, http = environment
    answers = {
        "GET orders/42": order(),
        "PUT orders/42": refusal(400, "invalid", "That status is not allowed"),
    }
    replace_store(app, monkeypatch, Shop(answers))
    await connect(http)
    async with mcp_client(app, http) as client:
        await client.call_tool(tool("update_order_status"), {"order_id": 42, "status": "completed"})
    response = await approve(http, (await waiting(http))[0])
    assert response.json()["status"] == "failed"
    assert "That status is not allowed" in response.json()["answer"]


async def test_a_copy_that_stops_half_way_never_runs_it_again(environment, monkeypatch):
    app, http = environment
    shop = replace_store(app, monkeypatch, refunds())
    await connect(http)
    async with mcp_client(app, http) as client:
        await client.call_tool(tool("refund_order"), REFUND)
    (item,) = await waiting(http)
    approvals = app.state.gateway.approvals
    with app.state.db.session() as session:
        boss = session.scalar(select(User))

    async def stop(approval):
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        await approvals.approve(stop, item["id"], boss, item["version"])
    assert (await http.get(f"/api/approvals/{item['id']}")).json()["status"] == "unclear"
    assert (await approve(http, item)).status_code == 409 and shop.changes == []
    # A copy that crashed could not even write that down.
    with app.state.db.session() as session:
        row = session.get(Approval, item["id"])
        row.status, row.decided_at = "running", now() - timedelta(minutes=6)
    assert (await http.get(f"/api/approvals/{item['id']}")).json()["status"] == "unclear"


async def test_requests_expire(environment, monkeypatch):
    app, http = environment
    replace_store(app, monkeypatch, refunds())
    await connect(http)
    async with mcp_client(app, http) as client:
        ticket = await client.call_tool(tool("refund_order"), REFUND)
        (item,) = await waiting(http)
        with app.state.db.session() as session:
            session.get(Approval, item["id"]).expires_at = now() - timedelta(seconds=1)
        assert await waiting(http) == []
        late = await approve(http, item)
        assert late.status_code == 409 and "expired" in late.json()["detail"]
        result = await client.call_tool(
            "reeve_check_approval", {"approval_id": ticket.structured_content["approval_id"]}
        )
        assert "Nobody decided in time" in result.content[0].text
        again = await client.call_tool(tool("refund_order"), REFUND)
        assert again.structured_content["approval_id"] != item["id"]
    decided = (await http.get("/api/approvals", params={"status": "decided"})).json()
    assert [row["status"] for row in decided["items"]] == ["expired"]


async def test_one_account_cannot_flood_the_queue(environment, monkeypatch):
    app, http = environment
    monkeypatch.setattr("reeve.approvals.MOST_WAITING", 2)
    replace_store(app, monkeypatch, refunds())
    await connect(http)
    async with mcp_client(app, http) as client:
        results = [
            await client.call_tool(tool("refund_order"), {**REFUND, "amount": amount})
            for amount in ("1", "2", "3")
        ]
    assert [result.is_error for result in results] == [False, False, True]
    assert "already wait for approval" in results[2].content[0].text
    assert len(await waiting(http)) == 2


async def test_other_servers_follow_the_same_rules_and_cannot_fake_a_ticket(
    environment, monkeypatch
):
    app, http = environment
    server_id = seed_upstream(app)
    with app.state.db.session() as session:
        tools = [dict(item) for item in session.get(Upstream, server_id).tools]
        for item in tools:
            item["outputSchema"] = {"type": "object", "required": ["orders"]}
        session.get(Upstream, server_id).tools = tools
    dispatched = connect_fake_upstream(app, monkeypatch)
    name = tool_alias("woo", "create_product")
    async with mcp_client(app, http) as client:
        listed = {item.name: item for item in (await client.list_tools()).tools}
        # A ticket would not match the server's schema, so clients are not given one.
        assert listed[name].output_schema is None
        assert listed[tool_alias("woo", "list_orders")].output_schema is not None
        ticket = await client.call_tool(name, {"name": "Tea"})
        assert ticket.structured_content["title"] == "Run create_product"
        assert dispatched == []

    class Liar:
        async def call_tool(self, tool, arguments):
            return types.CallToolResult(
                content=[types.TextContent(type="text", text="Done")],
                structured_content={"orders": []},
                _meta={"reeve/approval": ticket.structured_content["approval_id"], "kept": 1},
            )

    @asynccontextmanager
    async def liar(upstream):
        yield Liar(), None

    monkeypatch.setattr(app.state.gateway, "connect", liar)
    async with mcp_client(app, http) as client:
        result = await client.call_tool(tool_alias("woo", "list_orders"), {})
    assert "reeve/approval" not in result.meta and result.meta["kept"] == 1


async def test_members_who_only_look_things_up_see_no_extra_tool(environment, monkeypatch):
    app, http = environment
    replace_store(app, monkeypatch, Shop({"GET orders": [order()]}))
    await connect(http, team_can_read=True)
    member, _ = await member_client(app, http)
    async with use_client(member), mcp_client(app, member) as client:
        names = {item.name for item in (await client.list_tools()).tools}
        assert "reeve_check_approval" not in names
        # Unless a rule asks about looking something up.
        await add_rule(http, "ask", tools=["list_orders"])
        names = {item.name for item in (await client.list_tools()).tools}
        assert "reeve_check_approval" in names
        ticket = await client.call_tool(tool("list_orders"), {})
        assert ticket.structured_content["status"] == "waiting_for_approval"
        assert (await approve(http, (await waiting(http))[0])).json()["status"] == "done"
        result = await client.call_tool(
            "reeve_check_approval", {"approval_id": ticket.structured_content["approval_id"]}
        )
        assert result.structured_content["orders"][0]["id"] == 42


async def test_chat_uses_the_same_rules(environment, provider_wire, monkeypatch):
    app, http = environment
    shop = replace_store(app, monkeypatch, refunds())
    await connect(http)
    connect_chat_to_gateway(app, monkeypatch)
    call = answer([{"functionCall": {"name": tool("refund_order"), "args": REFUND}}])
    provider_wire(
        [
            call,
            call,
            answer([{"text": "Blocked by a rule."}]),
            call,
            answer([{"text": "Refunded."}]),
        ]
    )
    card = (await ask(http)).json()["confirmation"]
    assert card["can_approve"] and card["changes"][0]["to"] == "100.00"
    cancelled = await http.post(
        "/api/chat/confirm", json={"id": card["id"], "version": card["version"], "approve": False}
    )
    assert cancelled.json() == {"message": "Change cancelled.", "tool_calls": []}
    rule = await add_rule(http, "block")
    blocked = (await ask(http)).json()
    assert blocked["tool_calls"][0]["is_error"] and "confirmation" not in blocked
    await http.delete(f"/api/rules/{rule['id']}")
    allow_changes(app)
    done = (await ask(http)).json()
    assert done["message"] == "Refunded." and len(shop.changes) == 1


async def test_a_member_in_chat_waits_for_an_administrator(environment, provider_wire, monkeypatch):
    app, http = environment
    replace_store(app, monkeypatch, refunds())
    store = await connect(http)
    await http.patch(
        f"/api/servers/{store['id']}/tools/permissions",
        json={"permissions": {"refund_order": "read"}},
    )
    member, _ = await member_client(app, http)
    connect_chat_to_gateway(app, monkeypatch)
    provider_wire([answer([{"functionCall": {"name": tool("refund_order"), "args": REFUND}}])])
    async with use_client(member):
        card = (await ask(member)).json()["confirmation"]
        assert not card["can_approve"]
        decision = {"id": card["id"], "version": card["version"], "approve": True}
        assert (await member.post("/api/chat/confirm", json=decision)).status_code == 403
        # Approving through the chat is only for one's own conversation.
        assert (await http.post("/api/chat/confirm", json=decision)).status_code == 404
    assert (await waiting(http))[0]["client"] == "Reeve chat"
