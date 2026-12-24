"""Run every built-in store tool through a real MCP connection against the sample store.

Start the stack with compose.sample-store.yaml and finish tests.install_journey first,
then run: uv run python -m tests.live_store

The orders, product and coupon it creates stay behind, marked as checks.
"""

import asyncio
import json
import secrets
from contextlib import asynccontextmanager
from datetime import date, timedelta
from pathlib import Path

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from oauthlib.oauth1 import Client as Signer

from reeve.stores import PLATFORMS
from tests.deployed_config import console_url, credentials_path, store_url

ROOT = Path(__file__).resolve().parents[1]
BASE, STORE = console_url(), store_url()


class Store:
    """The store itself, for making orders and for checking Reeve's answers against it."""

    def __init__(self, http, credentials):
        self.http = http
        self.signer = Signer(
            credentials["woo_key"],
            client_secret=credentials["woo_secret"],
            signature_method="HMAC-SHA256",
        )

    async def request(self, method, path, body=None):
        url = f"{STORE}/wp-json/wc/v3/{path}"
        headers = self.signer.sign(url, http_method=method)[1]
        response = await self.http.request(method, url, headers=headers, json=body)
        response.raise_for_status()
        return response.json()

    async def order(self, product_id, quantity):
        return await self.request(
            "POST",
            "orders",
            {
                "status": "processing",
                "payment_method": "cod",
                "payment_method_title": "Cash on delivery",
                "customer_note": "Ring twice",
                "billing": {
                    "first_name": "Meera",
                    "last_name": "Iyer",
                    "email": "meera@example.com",
                    "country": "IN",
                    "state": "KA",
                },
                "shipping": {"address_1": "12 Lake Road", "country": "IN", "state": "KA"},
                "line_items": [{"product_id": product_id, "quantity": quantity}],
                "shipping_lines": [
                    {"method_id": "flat_rate", "method_title": "Courier", "total": "59.00"}
                ],
            },
        )


@asynccontextmanager
async def reeve(credentials):
    async with httpx2.AsyncClient(base_url=BASE, timeout=60) as http:
        signed_in = await http.post(
            "/api/auth/login",
            json={
                "email": credentials["admin_email"],
                "password": credentials["admin_password"],
            },
        )
        signed_in.raise_for_status()
        http.headers["X-CSRF-Token"] = signed_in.json()["csrf_token"]
        key = (await http.post("/api/keys", json={"name": "Store checks"})).json()
        # tests.live_approvals checks the waiting. Here every tool should simply run.
        default = (await http.get("/api/rules")).json()["default"]
        (await http.put("/api/rules/default", json={"effect": "allow"})).raise_for_status()
        try:
            async with (
                httpx2.AsyncClient(
                    headers={"Authorization": f"Bearer {key['key']}"}, timeout=60
                ) as transport,
                Client(streamable_http_client(f"{BASE}/mcp", http_client=transport)) as client,
            ):
                yield client
        finally:
            await http.put("/api/rules/default", json={"effect": default})
            await http.delete(f"/api/keys/{key['record']['id']}")


async def main():
    credentials = json.loads(credentials_path(ROOT).read_text("utf-8"))
    async with (
        httpx2.AsyncClient(timeout=60) as direct,
        reeve(credentials) as client,
    ):
        store, used = Store(direct, credentials), set()
        names = {
            tool.name.split("__")[1].rsplit("_", 1)[0]: tool.name
            for tool in (await client.list_tools()).tools
            if tool.name.startswith("woo__")
        }

        async def call(tool, expect_error=None, /, **arguments):
            used.add(tool)
            # Long names are shortened before the suffix that keeps them unique.
            result = await client.call_tool(names[tool[:24]], arguments)
            text = result.content[0].text
            if expect_error:
                assert result.is_error and expect_error in text, (tool, text)
                return text
            assert not result.is_error, (tool, text)
            return result.structured_content

        def passed(message):
            print("PASS", message, flush=True)

        sku = "CHECK-" + secrets.token_hex(4).upper()
        product = await call(
            "create_product", name="Check mug", price="250.00", sku=sku, stock_quantity=10
        )
        assert product["status"] == "draft"
        await call("create_product", "duplicated SKU", name="Check mug", price="250.00", sku=sku)
        changed = await call(
            "update_product", product_id=product["id"], sale_price="199.50", status="publish"
        )
        assert changed["changed"]["sale_price"] == {"from": "", "to": "199.50"}
        found = await call("list_products", sku=sku)
        assert [item["price"] for item in found["products"]] == ["199.50"]
        passed("A product is created once, put on sale and found again")

        stock = {"product_id": product["id"], "quantity": 2, "current_quantity": 10}
        assert (await call("update_stock", **stock))["stock_quantity"] == 2
        await call("update_stock", "It is now 2.", **stock)
        low, single = await asyncio.gather(
            call("list_low_stock", per_page=50), call("get_product", product_id=product["id"])
        )
        assert product["id"] in {item["id"] for item in low["products"]}
        assert single["stock_quantity"] == 2
        passed("Stock changes once, and a repeat is refused")

        before = await call("sales_summary")
        order = await store.order(product["id"], 2)
        order_id = order["id"]
        listed, single, customer, after = await asyncio.gather(
            call("list_orders", period="today", search="meera@example.com"),
            call("get_order", order_id=order_id),
            call("get_order_customer", order_id=order_id),
            call("sales_summary"),
        )
        assert order_id in {item["id"] for item in listed["orders"]}
        assert single["total"] == order["total"] == "458.00"
        assert "Meera" not in str([listed, single]) and "Lake Road" not in str([listed, single])
        assert (
            customer["email"] == "meera@example.com" and customer["customer_note"] == "Ring twice"
        )

        def orders(summary):
            return sum(sales["orders"] for sales in summary["sales"])

        assert orders(after) == orders(before) + 1
        passed("An order is found and counted, and only one tool says who placed it")

        note = {"order_id": order_id, "note": "Packed", "email_customer": False}
        noted = await call("add_order_note", **note)
        notes = await store.request("GET", f"orders/{order_id}/notes")
        assert {"id": noted["note_id"], "customer_note": False}.items() <= next(
            item for item in notes if item["note"] == "Packed"
        ).items()
        moved = await call("update_order_status", order_id=order_id, status="on-hold")
        assert moved["previous_status"] == "processing"
        await call("update_order_status", "refund_order", order_id=order_id, status="refunded")
        passed("Notes and status changes reach the store")

        refund = {
            "order_id": order_id,
            "amount": "199.50",
            "already_refunded": "0.00",
            "send_money": False,
            "items": [{"line_item_id": single["line_items"][0]["line_item_id"], "quantity": 1}],
            "restock": True,
            "reason": "Chipped",
        }
        await call("refund_order", "cannot send money back", **{**refund, "send_money": True})
        refunded = await call("refund_order", **refund)
        assert refunded["refunded_total"] == "199.50" and refunded["refundable"] == "258.50"
        await call("refund_order", "199.50 has been refunded", **refund)
        recorded = await store.request("GET", f"orders/{order_id}/refunds")
        assert [item["amount"] for item in recorded] == ["199.50"]
        assert recorded[0]["line_items"][0]["quantity"] == -1
        assert (await call("get_product", product_id=product["id"]))["stock_quantity"] == 1
        passed("A refund is recorded once with its items, and the stock comes back")

        code = "check-" + secrets.token_hex(4)
        last_day = date.today() + timedelta(days=30)
        coupon = await call(
            "create_coupon",
            code=code,
            discount_type="percent",
            amount="10",
            last_day=last_day.isoformat(),
            usage_limit=1,
        )
        assert coupon["stops_at"] == f"{last_day + timedelta(days=1)}T00:00:00"
        ended = await call("update_coupon", coupon_id=coupon["id"], last_day="2026-01-01")
        assert ended["stops_at"] == "2026-01-02T00:00:00"
        assert (await call("list_coupons", search=code))["total"] == 1
        passed("A coupon is created and ended")

        email = f"{secrets.token_hex(4)}@example.com"
        person = await store.request(
            "POST",
            "customers",
            {"email": email, "first_name": "Kabir", "password": secrets.token_hex(12)},
        )
        people, single = await asyncio.gather(
            call("list_customers", search=email), call("get_customer", customer_id=person["id"])
        )
        assert people["total"] == 1 and single["orders"] == 0 and single["email"] == email
        await call("get_customer", "Nothing in the store has that ID", customer_id=999_999)
        passed("Customers can be looked up")

        offered = {tool.name for tool in PLATFORMS["woocommerce"].tools}
        assert used == offered, f"Not checked: {offered - used}"
        passed(f"All {len(offered)} store tools were used")


if __name__ == "__main__":
    asyncio.run(main())
