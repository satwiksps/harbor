"""How Reeve reaches a WooCommerce store, and what it says when that goes wrong."""

import time

import httpcore2
import httpx2
import pytest
from oauthlib.oauth1 import SIGNATURE_HMAC_SHA256
from oauthlib.oauth1 import Client as Signer

from reeve.network import PrivateAddress, RedirectRefused, ResponseTooLarge
from reeve.stores.toolbox import StoreError
from reeve.stores.woocommerce.client import plain_text
from tests.stores.shop import DETAILS, INDEX, KEYS, Shop, basic, order, product, query, refusal


def raising(error):
    def answer(request):
        raise error

    return answer


async def test_connecting_learns_how_the_store_counts():
    shop = Shop()
    assert await shop.client().check() == DETAILS
    index, settings = shop.requests
    # The index is public, so the keys are not sent with it.
    assert "authorization" not in index.headers
    assert "namespaces" in query(index)["_fields"]
    assert basic(settings) == f"{KEYS['key']}:{KEYS['secret']}"
    assert all(request.headers["user-agent"].startswith("Reeve") for request in shop.requests)
    assert all(KEYS["secret"] not in str(request.url) for request in shop.requests)


@pytest.mark.parametrize(
    ("index", "zone"),
    [
        ({"timezone_string": "", "gmt_offset": -3.5}, "UTC-03:30"),
        ({"timezone_string": "Not/AZone", "gmt_offset": 1}, "UTC+01:00"),
        ({"timezone_string": None, "gmt_offset": None}, "UTC+00:00"),
    ],
)
async def test_stores_without_a_region_use_their_offset(index, zone):
    assert (await Shop(index={**INDEX, **index}).client().check()).timezone == zone


async def test_plain_http_stores_get_signatures_instead_of_the_secret():
    shop = Shop(index={**INDEX, "home": "http://localhost:8081/shop"})
    # The address inside Docker differs from the one WooCommerce knows itself by.
    store = shop.client("http://store:8080/shop")
    details = await store.check()
    assert details.signing_url == "http://localhost:8081/shop"
    request = shop.requests[-1]
    header = request.headers["authorization"]
    assert header.startswith("OAuth ") and KEYS["secret"] not in header
    values = dict(part.split("=", 1) for part in header.removeprefix("OAuth ").split(", "))
    signer = Signer(
        KEYS["key"],
        client_secret=KEYS["secret"],
        signature_method=SIGNATURE_HMAC_SHA256,
        nonce=values["oauth_nonce"].strip('"'),
        timestamp=values["oauth_timestamp"].strip('"'),
    )
    address = "http://localhost:8081" + request.url.raw_path.decode()
    assert signer.sign(address, http_method="GET")[1]["Authorization"] == header


async def test_https_store_that_believes_it_is_http_falls_back_to_signatures():
    def settings(request):
        if request.headers["authorization"].startswith("Basic"):
            return refusal(401, "woocommerce_rest_cannot_view", "Sorry, you cannot list resources.")
        return [{"id": "woocommerce_currency", "value": "EUR"}]

    details = await Shop({"GET settings/general": settings}).client().check()
    assert details.currency == "EUR" and details.signing_url == "http://shop.example.com"


async def test_refused_keys_report_the_first_reason():
    answer = refusal(
        401, "woocommerce_rest_cannot_view", "Sorry, you <b>cannot</b> list resources."
    )
    with pytest.raises(StoreError, match="did not accept these keys") as error:
        await Shop({"GET settings/general": answer}).client().check()
    assert error.value.detail == "Sorry, you cannot list resources."


@pytest.mark.parametrize(
    ("index", "message"),
    [
        ({**INDEX, "namespaces": ["wp/v2"]}, "does not have WooCommerce"),
        ([], "does not have WooCommerce"),
        (httpx2.Response(404, text="<html>Not found</html>"), "permalinks"),
        (httpx2.Response(403, text="<html>Blocked</html>"), "firewall or security plugin"),
        (httpx2.Response(200, text="<html>Back soon</html>"), "something other than JSON"),
        (httpx2.Response(429, text="slow down"), "limiting requests"),
    ],
)
async def test_connection_problems_say_what_to_check(index, message):
    with pytest.raises(StoreError, match=message) as error:
        await Shop(index=index).client().check()
    assert not error.value.uncertain


async def test_redirects_name_the_address_to_use():
    moved = raising(RedirectRefused("https://www.example.com/shop/wp-json/?_fields=name"))
    with pytest.raises(StoreError) as error:
        await Shop(index=moved).client().check()
    assert error.value.detail == "Use https://www.example.com/shop instead."
    with pytest.raises(StoreError) as error:
        await Shop(index=raising(RedirectRefused("javascript:alert(1)"))).client().check()
    assert error.value.detail == ""


@pytest.mark.parametrize(
    ("failure", "message", "uncertain"),
    [
        (httpcore2.ConnectError("secret-host"), "Could not connect", False),
        (httpcore2.ConnectTimeout("secret-host"), "Could not connect", False),
        (PrivateAddress("10.0.0.1"), "private network", False),
        (httpcore2.ReadTimeout("secret-host"), "too long", True),
        (httpcore2.ReadError("secret-host"), "connection to the store broke", True),
        (httpcore2.RemoteProtocolError("secret-host"), "connection to the store broke", True),
        (ResponseTooLarge("secret-host"), "too large", True),
        (RedirectRefused(""), "another address", True),
        (ValueError("secret-host"), "cannot read", True),
    ],
)
async def test_only_changes_that_may_have_happened_are_uncertain(failure, message, uncertain):
    shop = Shop({"GET products/7": raising(failure), "PUT products/7": raising(failure)})
    with pytest.raises(StoreError, match=message) as read:
        await shop.client().get("products/7")
    assert not read.value.uncertain
    store = shop.client()
    with pytest.raises(StoreError, match=message) as change:
        await store.send("PUT", "products/7", {"name": "New"})
    assert change.value.uncertain is uncertain
    assert ("may have gone through" in str(change.value)) is uncertain
    assert store.sent_change
    # One attempt each. Repeating a change is never Reeve's decision.
    assert len(shop.requests) == 2
    assert "secret-host" not in f"{read.value} {change.value} {change.value.detail}"


@pytest.mark.parametrize(
    ("response", "message", "detail", "uncertain"),
    [
        (
            refusal(400, "product_invalid_sku", "Invalid or duplicated SKU."),
            "refused the request",
            "Invalid or duplicated SKU.",
            False,
        ),
        (
            refusal(
                400,
                "rest_invalid_param",
                "Invalid parameter(s): status",
                params={"status": "status is not one of draft &amp; publish."},
            ),
            "refused the request",
            "status is not one of draft & publish.",
            False,
        ),
        (
            refusal(401, "woocommerce_rest_authentication_error", "Sin permisos de escritura"),
            "Read/Write",
            "",
            False,
        ),
        (refusal(401, "woocommerce_rest_cannot_edit", "No"), "did not accept", "No", False),
        (refusal(404, "woocommerce_rest_product_invalid_id", "Invalid ID."), "that ID", "", False),
        (refusal(500, "internal_error", "Oops"), "error 500", "Oops", True),
        (httpx2.Response(502, text="<h1>Bad gateway</h1>"), "error 502", "", True),
        (httpx2.Response(200, text="Warning: undefined index {}"), "other than JSON", "", True),
        (httpx2.Response(200, text='{"id": NaN}'), "other than JSON", "", True),
        (httpx2.Response(200, text='{"id": 1e999}'), "other than JSON", "", True),
        (httpx2.Response(200, text="[" * 100_000 + "]" * 100_000), "other than JSON", "", True),
    ],
)
async def test_store_answers_become_plain_advice(response, message, detail, uncertain):
    shop = Shop({"PUT products/7": response})
    with pytest.raises(StoreError, match=message) as error:
        await shop.client().send("PUT", "products/7", {})
    assert (error.value.detail, error.value.uncertain) == (detail, uncertain)


def test_text_from_a_store_cannot_keep_reeve_busy():
    started = time.monotonic()
    assert plain_text("<p>Fine &amp; <b>dandy</b></p>") == "Fine & dandy"
    assert plain_text("<" * 1_000_000, 5) == "<<<<<"
    assert time.monotonic() - started < 2


async def test_byte_order_mark_from_a_plugin_is_harmless():
    shop = Shop({"GET products/7": httpx2.Response(200, content=b'\xef\xbb\xbf{"id": 7}')})
    assert await shop.client().get("products/7") == {"id": 7}


async def test_lists_need_a_size():
    shop = Shop({"GET products": httpx2.Response(200, json=[product()])})
    with pytest.raises(StoreError, match="without its size"):
        await shop.client().page("products", 1, 20)
    shop = Shop({"GET products": {"unexpected": True}})
    with pytest.raises(StoreError, match="invalid list"):
        await shop.client().page("products", 1, 20)


@pytest.mark.parametrize("item", [None, {}, {"id": True}, {"id": -1}, {"id": "7"}])
async def test_records_need_a_real_id(item):
    with pytest.raises(StoreError, match="invalid record"):
        await Shop({"GET products": [item]}).call("list_products")


@pytest.mark.parametrize("lines", [{"a": 1}, [None], "none"])
async def test_malformed_orders_are_refused(lines):
    with pytest.raises(StoreError, match="invalid record"):
        await Shop({"GET orders/42": order(line_items=lines)}).call("get_order", order_id=42)
