"""Stores from the API to the AI client, with the store itself replaced."""
# ruff: noqa: F811

import asyncio
import json
import secrets
from contextlib import asynccontextmanager
from datetime import timedelta

import httpcore2
import httpx2
import pytest
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import select

from reeve.app import create_app
from reeve.config import Settings
from reeve.gateway import tool_alias
from reeve.models import Audit, Lease, Upstream, now
from reeve.schemas import clean_store_address
from reeve.stores import PLATFORMS, StoreError, one_at_a_time
from tests.backend.test_backend import (  # noqa: F401
    allow_changes,
    environment,
    member_client,
    use_client,
)
from tests.backend.test_chat_resilience import answer, ask, provider_wire  # noqa: F401
from tests.stores.shop import INDEX, KEYS, Shop, basic, order, product, refusal

FORM = {
    "url": "shop.example.com",
    "consumer_key": KEYS["key"],
    "consumer_secret": KEYS["secret"],
}


# Tests of the chat replace this class for the whole library.
HttpClient = httpx2.AsyncClient


def replace_store(app, monkeypatch, shop, client=HttpClient):
    """Answer the gateway's requests to stores from memory."""
    monkeypatch.setattr(
        app.state.gateway,
        "http_client",
        lambda headers=None: client(transport=httpx2.MockTransport(shop), headers=headers),
    )
    return shop


async def connect(http, **values):
    response = await http.post("/api/stores", json={**FORM, **values})
    assert response.status_code == 201, response.text
    return response.json()


@asynccontextmanager
async def mcp_client(app, http):
    key = (await http.post("/api/keys", json={"name": "external"})).json()["key"]
    async with (
        HttpClient(
            transport=httpx2.ASGITransport(app=app), headers={"Authorization": f"Bearer {key}"}
        ) as transport,
        Client(
            streamable_http_client("http://testserver/mcp", http_client=transport), cache=None
        ) as client,
    ):
        yield client


def tool(name, slug="tea-co"):
    return tool_alias(slug, name)


async def test_connecting_a_store_needs_only_an_address_and_keys(environment, monkeypatch):
    app, http = environment
    replace_store(app, monkeypatch, Shop())
    response = await http.post("/api/stores", json=FORM)
    store = response.json()
    assert store["name"] == "Tea & Co" and store["slug"] == "tea-co"
    assert store["kind"] == "woocommerce" and store["status"] == "Connected"
    assert store["url"] == "https://shop.example.com"
    assert store["store"] == {"name": "Tea & Co", "currency": "INR", "timezone": "Asia/Kolkata"}
    # Nobody else can use it until an administrator says so.
    assert {item["permission"] for item in store["tools"]} == {"write"}
    listed = await http.get("/api/servers")
    with app.state.db.session() as session:
        row = session.scalar(select(Upstream))
        assert row.credential.startswith("v1.")
        saved = json.dumps([row.credential, row.details, row.tools])
    for secret in KEYS.values():
        assert secret not in response.text + listed.text + saved


async def test_sharing_with_the_team_leaves_out_changes_and_customers(environment, monkeypatch):
    app, http = environment
    replace_store(app, monkeypatch, Shop({"GET orders": [order()]}))
    store = await connect(http, team_can_read=True)
    shared = {item["name"] for item in store["tools"] if item["permission"] == "read"}
    assert {"list_products", "get_order", "sales_summary"} <= shared
    assert not any(
        item["changes"] or item["personal"] for item in store["tools"] if item["name"] in shared
    )
    member, _ = await member_client(app, http)
    async with use_client(member), mcp_client(app, member) as client:
        names = {item.name for item in (await client.list_tools()).tools}
        assert names == {tool(name) for name in shared}
        result = await client.call_tool(tool("list_orders"), {})
        assert result.structured_content["orders"][0]["id"] == 42
        denied = await client.call_tool(tool("get_order_customer"), {"order_id": 42})
        assert denied.is_error and "not permitted" in denied.content[0].text


@pytest.mark.parametrize(
    ("form", "message"),
    [
        ({"consumer_key": KEYS["secret"]}, "The consumer key starts with ck_"),
        ({"consumer_secret": "cs_short"}, "The consumer secret starts with cs_"),
        ({"url": "http://shop.example.com"}, "public HTTPS address"),
        ({"url": "https://192.168.1.5"}, "REEVE_ALLOWED_INTERNAL_HOSTS"),
        ({"url": "https://user:pass@shop.example.com"}, "public HTTPS address"),
        ({"platform": "magento"}, "platform"),
    ],
)
async def test_mistakes_are_explained_before_anything_is_sent(
    environment, monkeypatch, form, message
):
    app, http = environment
    shop = replace_store(app, monkeypatch, Shop())
    response = await http.post("/api/stores", json={**FORM, **form})
    assert response.status_code == 422 and message in response.json()["detail"]
    assert "Value error" not in response.text and shop.requests == []
    assert (await http.get("/api/servers")).json() == []


async def test_a_store_that_refuses_is_not_saved(environment, monkeypatch):
    app, http = environment
    answers = {"GET settings/general": refusal(401, "woocommerce_rest_cannot_view", "Sorry.")}
    replace_store(app, monkeypatch, Shop(answers))
    response = await http.post("/api/stores", json=FORM)
    assert response.status_code == 422 and "did not accept these keys" in response.json()["detail"]
    assert (await http.get("/api/servers")).json() == []


async def test_only_administrators_manage_stores(environment, monkeypatch):
    app, http = environment
    shop = replace_store(app, monkeypatch, Shop())
    store = await connect(http)
    member, _ = await member_client(app, http)
    sent = len(shop.requests)
    async with use_client(member):
        assert (await member.post("/api/stores", json=FORM)).status_code == 403
        edited = await member.patch(f"/api/stores/{store['id']}", json={"name": "Mine"})
        assert edited.status_code == 403
    assert len(shop.requests) == sent


@pytest.mark.parametrize(
    ("typed", "address"),
    [
        ("shop.example.com", "https://shop.example.com"),
        (" https://shop.example.com/ ", "https://shop.example.com"),
        ("https://shop.example.com/wp-admin/admin.php?page=wc", "https://shop.example.com"),
        ("https://example.com/shop/wp-json/wc/v3/#top", "https://example.com/shop"),
        ("http://store:8080", "http://store:8080"),
        ("ftp://shop.example.com", "ftp://shop.example.com"),
    ],
)
def test_addresses_are_accepted_as_people_copy_them(typed, address):
    assert clean_store_address(typed) == address


async def test_several_stores_stay_apart(environment, monkeypatch):
    app, http = environment
    dollars = [
        {"id": "woocommerce_currency", "value": "USD"},
        {"id": "woocommerce_price_num_decimals", "value": "2"},
    ]
    shops = {
        "shop.example.com": Shop({"GET products/7": product()}),
        "us.example.com": Shop(
            {"GET products/7": product(name="Black tea"), "GET settings/general": dollars}
        ),
    }
    replace_store(app, monkeypatch, lambda request: shops[request.url.host](request))
    await connect(http)
    second = await connect(http, url="us.example.com", consumer_key="ck_us_0123456789")
    unreadable = await connect(http, name="चाय")
    assert second["slug"] == "tea-co-2" and unreadable["slug"] == "store"
    async with mcp_client(app, http) as client:
        first = await client.call_tool(tool("get_product"), {"product_id": 7})
        other = await client.call_tool(tool("get_product", "tea-co-2"), {"product_id": 7})
        described = {item.name: item.description for item in (await client.list_tools()).tools}
    assert first.structured_content["name"] == "Assam tea"
    assert first.structured_content["currency"] == "INR"
    assert other.structured_content["name"] == "Black tea"
    assert other.structured_content["currency"] == "USD"
    assert described[tool("get_product")].startswith("[Tea & Co] ")
    assert basic(shops["us.example.com"].requests[-1]).startswith("ck_us_0123456789:")
    assert all(
        request.url.host == "shop.example.com" for request in shops["shop.example.com"].requests
    )


async def test_activity_keeps_the_outcome_but_not_the_stores_words(environment, monkeypatch):
    app, http = environment
    allow_changes(app)
    answers = {
        "GET orders/42": order(),
        "PUT orders/42": refusal(400, "invalid", "Meera Iyer has a hold"),
        "POST orders/42/notes": refusal(500, "internal_error", "Oops"),
        "GET customers": refusal(500, "internal_error", "Oops"),
    }
    replace_store(app, monkeypatch, Shop(answers))
    await connect(http)
    async with mcp_client(app, http) as client:
        refused = await client.call_tool(
            tool("update_order_status"), {"order_id": 42, "status": "completed"}
        )
        unclear = await client.call_tool(
            tool("add_order_note"), {"order_id": 42, "note": "Hi", "email_customer": False}
        )
        read = await client.call_tool(tool("list_customers"), {})
        invalid = await client.call_tool(tool("get_order"), {"order_id": 0})
    assert "Meera Iyer has a hold" in refused.content[0].text
    assert "may have" not in refused.content[0].text
    assert unclear.content[0].text.count("may have gone through") == 1
    # An administrator-only read is still a read. Nothing could have changed.
    assert "may have" not in read.content[0].text
    assert invalid.is_error
    with app.state.db.session() as session:
        rows = session.scalars(select(Audit).order_by(Audit.timestamp)).all()
        assert [row.outcome for row in rows] == [
            "tool_error",
            # The store may have saved the note, so this is not a clear refusal.
            "error",
            "tool_error",
            "invalid_arguments",
        ]
        assert rows[0].error == "The store refused the request."
        assert "Meera" not in str([row.error for row in rows])


# Simultaneous calls need a database that allows more than one connection.
@pytest.mark.parametrize("environment", ["file"], indirect=True)
async def test_a_slow_store_reports_whether_a_change_was_sent(environment, monkeypatch):
    app, http = environment
    allow_changes(app)

    shop = Shop({"GET orders/42": order()})

    async def handle(request):
        if request.method != "GET" or request.url.path.endswith("orders/41"):
            await asyncio.sleep(30)
        return shop(request)

    replace_store(app, monkeypatch, handle)
    await connect(http)
    async with mcp_client(app, http) as client:
        # The first call also starts the process that checks arguments.
        await client.call_tool(tool("get_order"), {"order_id": 42})
        app.state.settings.tool_timeout_seconds = 2
        before, after = await asyncio.gather(
            client.call_tool(tool("update_order_status"), {"order_id": 41, "status": "completed"}),
            client.call_tool(tool("update_order_status"), {"order_id": 42, "status": "completed"}),
        )
    assert "deadline" in before.content[0].text and "may have" not in before.content[0].text
    assert "may have completed" in after.content[0].text


async def test_editing_a_store(environment, monkeypatch):
    app, http = environment
    shop = replace_store(app, monkeypatch, Shop())
    store = await connect(http, team_can_read=True)
    path = f"/api/stores/{store['id']}"

    renamed = (await http.patch(path, json={"name": "Tea"})).json()
    assert renamed["name"] == "Tea" and renamed["slug"] == "tea-co"
    assert renamed["tools"] == store["tools"]

    rekeyed = await http.patch(
        path, json={"consumer_key": "ck_new_0123456789", "consumer_secret": "cs_new_0123456789"}
    )
    assert rekeyed.status_code == 200
    assert basic(shop.requests[-1]) == "ck_new_0123456789:cs_new_0123456789"
    assert rekeyed.json()["tools"] == store["tools"]

    half = await http.patch(path, json={"consumer_key": "ck_new_0123456789"})
    assert half.status_code == 422 and "both" in half.json()["detail"]
    # Saved keys must never be sent to an address someone just typed.
    sent = len(shop.requests)
    moved = await http.patch(path, json={"url": "https://other.example.com"})
    assert moved.status_code == 422 and len(shop.requests) == sent

    moved = await http.patch(path, json={**FORM, "url": "https://other.example.com"})
    assert moved.status_code == 200, moved.text
    assert moved.json()["url"] == "https://other.example.com"
    assert {item["permission"] for item in moved.json()["tools"]} == {"write"}


async def test_a_failed_edit_changes_nothing(environment, monkeypatch):
    app, http = environment
    shop = replace_store(app, monkeypatch, Shop())
    store = await connect(http)
    shop.answers["GET settings/general"] = refusal(401, "woocommerce_rest_cannot_view", "Sorry.")
    response = await http.patch(f"/api/stores/{store['id']}", json={**FORM, "name": "New"})
    assert response.status_code == 422
    after = (await http.get("/api/servers")).json()[0]
    assert after["name"] == "Tea & Co" and after["status"] == "Connected"


async def test_an_edit_made_meanwhile_is_not_overwritten(environment, monkeypatch):
    app, http = environment
    shop = replace_store(app, monkeypatch, Shop())
    store = await connect(http)

    def rename_first(request):
        with app.state.db.session() as session:
            row = session.get(Upstream, store["id"])
            row.name, row.revision = "Renamed", row.revision + 1
        return INDEX

    shop.index = rename_first
    response = await http.patch(f"/api/stores/{store['id']}", json={**FORM, "name": "Mine"})
    assert response.status_code == 409
    assert (await http.get("/api/servers")).json()[0]["name"] == "Renamed"


async def test_a_host_that_is_no_longer_allowed_says_so(environment, monkeypatch):
    app, http = environment
    shop = replace_store(app, monkeypatch, Shop())
    app.state.settings.internal_hosts.add("store")
    await connect(http, url="http://store:8080")
    app.state.settings.internal_hosts.discard("store")
    shop.requests.clear()
    async with mcp_client(app, http) as client:
        result = await client.call_tool(tool("list_products"), {})
    assert result.is_error and "REEVE_ALLOWED_INTERNAL_HOSTS" in result.content[0].text
    assert shop.requests == []


async def test_store_settings_have_one_way_in(environment, monkeypatch):
    app, http = environment
    replace_store(app, monkeypatch, Shop())
    store = await connect(http)
    path = f"/api/servers/{store['id']}"
    for values in ({"url": "https://mcp.example.com"}, {"credential": "x"}, {"auth_type": "none"}):
        assert (await http.patch(path, json=values)).status_code == 422
    paused = await http.patch(path, json={"enabled": False})
    assert paused.json()["status"] == "Disabled"
    assert (await http.patch(path, json={"enabled": True})).json()["status"] == "Connected"
    server = await http.post(
        "/api/servers", json={"name": "Docs", "slug": "docs", "url": "https://mcp.example.com/mcp"}
    )
    edited = await http.patch(f"/api/stores/{server.json()['id']}", json={"name": "No"})
    assert edited.status_code == 404


async def test_healthy_stores_are_left_alone_between_checks(environment, monkeypatch):
    app, http = environment
    shop = replace_store(app, monkeypatch, Shop())
    store = await connect(http)

    async def checks_after(minutes=0, **changes):
        with app.state.db.session() as session:
            row = session.get(Upstream, store["id"])
            row.last_checked_at = now() - timedelta(minutes=minutes)
            for name, value in changes.items():
                setattr(row, name, value)
        shop.requests.clear()
        await app.state.gateway.refresh_all()
        return len(shop.requests) > 0

    assert not await checks_after(minutes=4)
    assert await checks_after(minutes=6)
    assert not await checks_after(minutes=0.2, status="Unreachable")
    assert await checks_after(minutes=1, status="Unreachable")
    # One that starts together with Reeve has never connected, so there is nothing to spare.
    assert await checks_after(minutes=0.2, status="Unreachable", details=None)
    # An upgrade that brings other tools is picked up at once.
    assert await checks_after(minutes=1, tools=[])
    shop.index = httpx2.Response(503, text="maintenance")
    assert await checks_after(minutes=6)
    failed = (await http.get("/api/servers")).json()[0]
    assert failed["status"] == "Unreachable" and "error 503" in failed["last_error"]
    assert len(failed["tools"]) == len(store["tools"])


async def test_unattended_setup_can_include_a_store(tmp_path, monkeypatch):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'reeve.db'}",
        testing=True,
        secret_key=secrets.token_urlsafe(48),
        allowed_internal_hosts="store",
        initial_connections=json.dumps(
            [
                {
                    "kind": "woocommerce",
                    "name": "Sample",
                    "slug": "woo",
                    "url": "http://store:8080",
                    "consumer_key": KEYS["key"],
                    "consumer_secret": KEYS["secret"],
                }
            ]
        ),
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        replace_store(app, monkeypatch, Shop())
        await app.state.gateway.refresh_all()
        with app.state.db.session() as session:
            row = session.scalar(select(Upstream))
            assert row.status == "Connected", row.last_error
            assert set(row.permissions) == set(PLATFORMS["woocommerce"].tools.team_reads())
            assert KEYS["secret"] not in row.credential


async def test_chat_reviews_changes_but_not_reads(environment, provider_wire, monkeypatch):
    from tests.backend.test_catalog import connect_chat_to_gateway

    app, http = environment
    shop = replace_store(
        app,
        monkeypatch,
        Shop(
            {
                "GET orders/42": order(),
                "GET payment_gateways/stripe": {"method_supports": ["refunds"]},
                "POST orders/42/refunds": {"id": 90},
            }
        ),
    )
    await connect(http)
    connect_chat_to_gateway(app, monkeypatch)
    refund = {"order_id": 42, "amount": "100", "already_refunded": "0.00", "send_money": True}
    provider_wire(
        [
            answer(
                [{"functionCall": {"name": tool("get_order_customer"), "args": {"order_id": 42}}}]
            ),
            answer([{"functionCall": {"name": tool("refund_order"), "args": refund}}]),
        ]
    )
    response = await ask(http)
    assert response.status_code == 200, response.text
    data = response.json()
    assert [call["is_error"] for call in data["tool_calls"]] == [False]
    assert data["confirmation"]["arguments"] == refund and shop.changes == []
    card = data["confirmation"]
    decided = await http.post(
        "/api/chat/confirm", json={"id": card["id"], "version": card["version"], "approve": True}
    )
    assert decided.json()["message"] == (
        "Refunded 100.00 INR on order 1042 and returned the money."
    )
    assert len(shop.changes) == 1


async def test_a_change_with_no_clear_result_blocks_its_repeat(environment, monkeypatch):
    app, http = environment
    allow_changes(app)

    def lost(request):
        raise httpcore2.ReadTimeout("")

    answers = {
        "GET orders/42": order(),
        "GET orders/43": order(id=43),
        "POST orders/42/refunds": lost,
        "POST orders/43/refunds": {"id": 91},
    }
    shop = replace_store(app, monkeypatch, Shop(answers))
    await connect(http)
    arguments = {"order_id": 42, "amount": "100", "already_refunded": "0", "send_money": False}
    async with mcp_client(app, http) as client:
        first = await client.call_tool(tool("refund_order"), arguments)
        repeat = await client.call_tool(tool("refund_order"), arguments)
        other = await client.call_tool(tool("refund_order"), {**arguments, "order_id": 43})
    assert "may have gone through" in first.content[0].text
    assert "still running, or ended without a clear result" in repeat.content[0].text
    assert not other.is_error
    assert len(shop.changes) == 2


async def test_the_lease_is_shared_and_only_kept_when_the_result_is_unknown(environment):
    db = environment[0].state.db

    def leases():
        with db.session() as session:
            return len(session.scalars(select(Lease)).all())

    async with one_at_a_time(db, "refund:1", 60):
        async with one_at_a_time(db, "refund:2", 60):
            assert leases() == 2
        with pytest.raises(StoreError, match="still running"):
            async with one_at_a_time(db, "refund:1", 60):
                pytest.fail("Two copies changed the same order at once")
    assert leases() == 0
    with pytest.raises(StoreError):
        async with one_at_a_time(db, "refund:1", 60):
            raise StoreError("Refused")
    assert leases() == 0
    for problem in (StoreError("Lost", uncertain=True), TimeoutError(), asyncio.CancelledError()):
        with pytest.raises(type(problem)):
            async with one_at_a_time(db, type(problem).__name__, 60):
                raise problem
    assert leases() == 3
