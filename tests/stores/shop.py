"""A stand-in for WooCommerce that answers with real response shapes and records requests."""

import base64
import json
from contextlib import nullcontext
from urllib.parse import parse_qsl

import httpx2

from reeve.stores.details import StoreDetails
from reeve.stores.woocommerce import WooCommerce, tools

KEYS = {"key": "ck_test_0123456789", "secret": "cs_test_9876543210"}
INDEX = {
    "name": "Tea &amp; Co",
    "home": "https://shop.example.com",
    "timezone_string": "Asia/Kolkata",
    "gmt_offset": 5.5,
    "namespaces": ["wp/v2", "wc/v3"],
}
SETTINGS = [
    {"id": "woocommerce_currency", "value": "INR"},
    {"id": "woocommerce_price_num_decimals", "value": "2"},
]
DETAILS = StoreDetails("Tea & Co", "INR", 2, "Asia/Kolkata")


def refusal(status, code, message, **data):
    return httpx2.Response(
        status, json={"code": code, "message": message, "data": {"status": status, **data}}
    )


class Shop:
    """Answers by method and path below wc/v3. A value can also be a function of the request."""

    def __init__(self, answers=None, *, index=INDEX, details=DETAILS):
        self.answers = {"GET settings/general": SETTINGS} | (answers or {})
        self.index, self.details = index, details
        self.requests: list[httpx2.Request] = []

    def __call__(self, request):
        self.requests.append(request)
        path = request.url.path.split("/wp-json/", 1)[1]
        if not path:
            answer = self.index
        else:
            path = path.removeprefix("wc/v3/")
            answer = self.answers.get(f"{request.method} {path}")
        if callable(answer):
            answer = answer(request)
        if answer is None:
            return refusal(404, "rest_no_route", "No route was found")
        if isinstance(answer, httpx2.Response):
            return answer
        headers = {}
        if isinstance(answer, list) and "page" in query(request):
            size = int(query(request)["per_page"])
            start = (int(query(request)["page"]) - 1) * size
            headers = {
                "X-WP-Total": str(len(answer)),
                "X-WP-TotalPages": str(-(-len(answer) // size)),
            }
            answer = answer[start : start + size]
        return httpx2.Response(200, json=answer, headers=headers)

    def client(self, url="https://shop.example.com", one_at_a_time=lambda name: nullcontext()):
        http = httpx2.AsyncClient(transport=httpx2.MockTransport(self))
        return WooCommerce(http, url, KEYS, self.details, one_at_a_time)

    async def call(self, tool, /, **arguments):
        return await tools.call(self.client(), tool, arguments)

    @property
    def changes(self):
        """What was sent to the store, apart from reads."""
        return [
            (request.method, request.url.path.split("/wc/v3/", 1)[1], json.loads(request.content))
            for request in self.requests
            if request.method != "GET"
        ]


def query(request) -> dict[str, str]:
    return dict(parse_qsl(request.url.query.decode()))


def basic(request) -> str:
    return base64.b64decode(request.headers["authorization"].removeprefix("Basic ")).decode()


def product(**values):
    return {
        "id": 7,
        "name": "Assam tea",
        "sku": "ASSAM",
        "status": "publish",
        "type": "simple",
        "price": "300.00",
        "regular_price": "300.00",
        "sale_price": "",
        "manage_stock": True,
        "stock_quantity": 12,
        "stock_status": "instock",
        "permalink": "https://shop.example.com/product/assam-tea/",
        **values,
    }


def order(**values):
    """Two teas and one pot with 10% tax, delivered for 50: 600 + 60 + 400 + 40 + 50."""
    return {
        "id": 42,
        "number": "1042",
        "status": "processing",
        "date_created": "2026-12-20T10:00:00",
        "currency": "INR",
        "total": "1150.00",
        "total_tax": "100.00",
        "shipping_total": "50.00",
        "discount_total": "0.00",
        "payment_method": "stripe",
        "payment_method_title": "Card",
        "customer_id": 5,
        "customer_note": "Leave it with Ravi",
        "billing": {"first_name": "Meera", "last_name": "Iyer", "email": "meera@example.com"},
        "shipping": {"address_1": "12 Lake Road", "country": "IN", "state": "KA"},
        "line_items": [
            line(1, "Assam tea", 2, "600.00", "60.00"),
            line(2, "Teapot", 1, "400.00", "40.00"),
        ],
        "shipping_lines": [
            {"id": 3, "method_title": "Courier", "total": "50.00", "total_tax": "0.00", "taxes": []}
        ],
        "fee_lines": [],
        "coupon_lines": [],
        "refunds": [],
        **values,
    }


def line(number, name, quantity, total, tax):
    return {
        "id": number,
        "name": name,
        "product_id": number + 6,
        "variation_id": 0,
        "sku": name[:5].upper(),
        "quantity": quantity,
        "total": total,
        "total_tax": tax,
        "taxes": [{"id": 9, "total": tax, "subtotal": tax}],
    }


def past_refund(origin, quantity, total, tax="0.00"):
    """One earlier refund, as GET orders/{id}/refunds lists it."""
    return {
        "id": 80,
        "line_items": [
            {
                "id": 81,
                "quantity": -quantity,
                "total": f"-{total}",
                "total_tax": f"-{tax}",
                "meta_data": [{"key": "_refunded_item_id", "value": str(origin)}],
            }
        ],
        "shipping_lines": [],
        "fee_lines": [],
    }
