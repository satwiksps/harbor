import httpcore2
import pytest

from reeve.stores import details as details_module
from reeve.stores.details import StoreDetails
from reeve.stores.toolbox import StoreError
from tests.stores.shop import DETAILS, Shop, order, past_refund, query, refusal

CARD = {"GET payment_gateways/stripe": {"method_supports": ["products", "refunds"]}}


def refund_shop(stored=None, refunds=None, **answers):
    return Shop(
        {
            "GET orders/42": order(**(stored or {})),
            "GET orders/42/refunds": lambda request: refunds or [],
            "POST orders/42/refunds": {"id": 90},
            **CARD,
            **answers,
        }
    )


def lines_sent(shop):
    return {line["id"]: line for line in shop.changes[0][2]["line_items"]}


async def test_orders_never_reveal_the_customer():
    shop = Shop({"GET orders": [order()], "GET orders/42": order()})
    listed = await shop.call("list_orders")
    single = await shop.call("get_order", order_id=42)
    for result in (listed, single):
        text = str(result)
        assert not any(word in text for word in ("Meera", "Iyer", "@example", "Lake", "Ravi"))
    assert single["delivery_region"] == {"country": "IN", "state": "KA"}
    assert single["shipping_lines"][0]["line_item_id"] == 3
    # The store is not even asked for them.
    assert all("billing" not in query(request)["_fields"] for request in shop.requests)


async def test_the_customer_has_a_tool_of_its_own():
    shop = Shop({"GET orders/42": order()})
    result = await shop.call("get_order_customer", order_id=42)
    assert result["email"] == "meera@example.com"
    assert result["shipping"]["address_1"] == "12 Lake Road"
    assert result["customer_note"] == "Leave it with Ravi" and result["customer_id"] == 5


async def test_order_shows_what_can_still_be_refunded():
    refunds = [{"id": 80, "reason": "Dented", "total": "-150.00"}, {"id": 81, "total": "-50.00"}]
    result = await Shop({"GET orders/42": order(refunds=refunds)}).call("get_order", order_id=42)
    assert result["refunded_total"] == "200.00" and result["refundable"] == "950.00"
    assert result["refunds"][0] == {"id": 80, "amount": "150.00", "reason": "Dented"}


async def test_days_include_both_midnights(monkeypatch):
    # WooCommerce compares with "later than" and "earlier than", never "or equal".
    shop = Shop({"GET orders": []})
    await shop.call("list_orders", first_day="2026-03-01", last_day="2026-03-31")
    sent = query(shop.requests[0])
    assert sent["after"] == "2026-02-28T23:59:59" and sent["before"] == "2026-04-01T00:00:00"
    monkeypatch.setattr(
        details_module, "datetime", type("Clock", (details_module.datetime,), {"now": fixed_now})
    )
    await shop.call("list_orders", period="today")
    # 19:00 in UTC is already the next day in India.
    assert query(shop.requests[1])["after"] == "2026-12-24T23:59:59"
    await shop.call("list_orders", status="any")
    assert not {"after", "before", "status"} & query(shop.requests[2]).keys()


def fixed_now(zone):
    from datetime import datetime

    return datetime(2026, 12, 24, 19, 0, tzinfo=zone)


async def test_status_changes_are_checked_and_described():
    shop = Shop({"GET orders/42": order(), "PUT orders/42": order(status="completed")})
    result = await shop.call("update_order_status", order_id=42, status="completed")
    assert result["summary"] == "Order 1042 went from processing to completed."
    assert shop.changes == [("PUT", "orders/42", {"status": "completed"})]
    shop = Shop({"GET orders/42": order(), "PUT orders/42": order()})
    with pytest.raises(StoreError, match="did not confirm") as error:
        await shop.call("update_order_status", order_id=42, status="completed")
    assert error.value.uncertain


@pytest.mark.parametrize("status", ["refunded", "trash"])
async def test_statuses_with_hidden_consequences_are_refused(status):
    shop = Shop({"GET orders/42": order()})
    with pytest.raises(StoreError):
        await shop.call("update_order_status", order_id=42, status=status)
    assert shop.requests == []


async def test_notes_say_who_reads_them():
    shop = Shop({"POST orders/42/notes": {"id": 5}})
    result = await shop.call("add_order_note", order_id=42, note="Sent", email_customer=True)
    assert "sent it to the customer" in result["summary"]
    assert shop.changes[0][2] == {"note": "Sent", "customer_note": True}


async def test_full_refund_covers_every_line_and_its_tax():
    shop = refund_shop()
    result = await shop.call(
        "refund_order", order_id=42, amount="1150.00", already_refunded="0", send_money=True
    )
    sent = shop.changes[0][2]
    assert sent["amount"] == "1150.00" and sent["api_refund"] is True
    assert sent["api_restock"] is False
    lines = lines_sent(shop)
    assert lines[1] == {
        "id": 1,
        "quantity": 2,
        "refund_total": 600.0,
        "refund_tax": [{"id": 9, "refund_total": 60.0}],
    }
    assert lines[3] == {"id": 3, "refund_total": 50.0}
    assert result["refunded_total"] == "1150.00" and result["refundable"] == "0.00"
    assert result["summary"] == "Refunded 1150.00 INR on order 1042 and returned the money."


async def test_part_of_a_line_is_split_between_price_and_tax():
    shop = refund_shop()
    result = await shop.call(
        "refund_order",
        order_id=42,
        amount="300.00",
        already_refunded="0",
        send_money=False,
        items=[{"line_item_id": 1, "quantity": 1}],
        restock=True,
        reason=" Torn box ",
    )
    sent = shop.changes[0][2]
    line = lines_sent(shop)[1]
    # 300 of the 330 this tea cost, in the same proportion as its price and tax.
    assert line["quantity"] == 1
    assert line["refund_total"] == 272.73 and line["refund_tax"][0]["refund_total"] == 27.27
    assert sent["api_restock"] is True and sent["reason"] == "Torn box"
    assert result["summary"].endswith("without moving any money.")
    # No payment provider is involved, so none is asked.
    assert not any("payment_gateways" in str(request.url) for request in shop.requests)


async def test_general_refund_leaves_lines_alone():
    shop = refund_shop()
    await shop.call("refund_order", order_id=42, amount="20", already_refunded="0", send_money=True)
    assert shop.changes[0][2]["line_items"] == [] and shop.changes[0][2]["amount"] == "20.00"


@pytest.mark.parametrize(
    ("stored", "refunds", "arguments", "message", "detail"),
    [
        ({}, [], {"already_refunded": "10"}, "refunds on this order changed", "0.00 has been"),
        ({}, [], {"amount": "1150.01"}, "more than is left", "1150.00 is left."),
        ({}, [], {"amount": "0"}, "more than zero", ""),
        ({}, [], {"items": [{"line_item_id": 99}]}, "no such line", "Unknown line: 99."),
        (
            {},
            [],
            {"items": [{"line_item_id": 1, "quantity": 3}]},
            "more than was ordered",
            "Line 1 has 2 left.",
        ),
        (
            {},
            [],
            {"amount": "331", "items": [{"line_item_id": 1, "quantity": 1}]},
            "worth less than the amount",
            "They come to 330.00.",
        ),
        ({}, [], {"items": [{"line_item_id": 1}, {"line_item_id": 1}]}, "once", ""),
        ({}, [], {"restock": True}, "Name the items", ""),
        (
            {"refunds": [{"id": 80, "total": "-330.00"}]},
            [past_refund(1, 1, "300.00", "30.00")],
            {"already_refunded": "330", "items": [{"line_item_id": 1, "quantity": 2}]},
            "more than was ordered",
            "Line 1 has 1 left.",
        ),
        (
            # The whole line was refunded in money, but no quantity was recorded.
            {"refunds": [{"id": 80, "total": "-660.00"}]},
            [past_refund(1, 0, "600.00", "60.00")],
            {"already_refunded": "660", "items": [{"line_item_id": 1, "quantity": 1}]},
            "worth less than the amount",
            "They come to 0.00.",
        ),
        ({"payment_method": ""}, [], {"send_money": True}, "no payment method", ""),
        (
            {"payment_method": "cod", "payment_method_title": "Cash"},
            [],
            {"send_money": True},
            "cannot send money back",
            "Payment method: Cash.",
        ),
    ],
)
async def test_wrong_refunds_never_reach_the_store(stored, refunds, arguments, message, detail):
    shop = refund_shop(stored, refunds)
    with pytest.raises(StoreError, match=message) as error:
        await shop.call(
            "refund_order",
            **{
                "order_id": 42,
                "amount": "100",
                "already_refunded": "0",
                "send_money": False,
                **arguments,
            },
        )
    assert detail in error.value.detail and not error.value.uncertain
    assert shop.changes == []


async def test_repeating_a_refund_that_timed_out_does_not_pay_twice():
    paid = []

    def pay(request):
        paid.append(request)
        raise httpcore2.ReadTimeout("")

    shop = refund_shop(
        **{
            "GET orders/42": lambda request: order(
                refunds=[{"id": 90, "total": "-100.00"}] if paid else []
            ),
            "POST orders/42/refunds": pay,
        }
    )
    arguments = {"order_id": 42, "amount": "100", "already_refunded": "0", "send_money": True}
    with pytest.raises(StoreError, match="may have gone through") as first:
        await shop.call("refund_order", **arguments)
    assert first.value.uncertain
    with pytest.raises(StoreError, match="refunds on this order changed"):
        await shop.call("refund_order", **arguments)
    assert len(paid) == 1


async def test_a_payment_provider_failure_stays_uncertain():
    shop = refund_shop(
        **{
            "POST orders/42/refunds": refusal(
                500, "woocommerce_rest_cannot_create_order_refund", "The provider timed out"
            )
        }
    )
    with pytest.raises(StoreError) as error:
        await shop.call(
            "refund_order", order_id=42, amount="100", already_refunded="0", send_money=True
        )
    assert error.value.uncertain and error.value.detail == "The provider timed out"


async def test_currencies_without_decimals_refund_whole_units():
    yen = StoreDetails("Tea", "JPY", 0, "Asia/Tokyo")
    stored = order(currency="JPY", total="1150", total_tax="100")
    shop = Shop({"GET orders/42": stored, "POST orders/42/refunds": {"id": 90}}, details=yen)
    shop.answers["GET orders/42/refunds"] = lambda request: []
    await shop.call(
        "refund_order",
        order_id=42,
        amount="100",
        already_refunded="0",
        send_money=False,
        items=[{"line_item_id": 1}],
    )
    line = lines_sent(shop)[1]
    assert (line["refund_total"], line["refund_tax"][0]["refund_total"]) == (91.0, 9.0)
    assert shop.changes[0][2]["amount"] == "100"


async def test_sales_add_up_across_pages_and_skip_orders_that_never_sold():
    orders = [order(id=number) for number in range(1, 151)]
    orders += [order(id=200, status="cancelled"), order(id=201, status="pending")]
    orders += [order(id=202, currency="USD", refunds=[{"id": 1, "total": "-150.00"}])]
    shop = Shop({"GET orders": orders})
    result = await shop.call("sales_summary", period="last_7_days")
    rupees, dollars = result["sales"]
    assert rupees["currency"] == "INR" and rupees["orders"] == 150
    assert rupees["gross"] == rupees["net"] == "172500.00"
    assert rupees["shipping_included"] == "7500.00"
    assert dollars["net"] == "1000.00" and dollars["refunds"] == "150.00"
    assert result["orders_by_status"] == {"processing": 151, "cancelled": 1, "pending": 1}
    assert result["timezone"] == DETAILS.timezone and len(shop.requests) == 2


async def test_sales_refuse_a_total_they_cannot_finish():
    shop = Shop({"GET orders": [order(id=number) for number in range(1, 1002)]})
    with pytest.raises(StoreError, match="Choose fewer days") as error:
        await shop.call("sales_summary", period="last_30_days")
    assert "1001 orders" in error.value.detail and len(shop.requests) == 1
    with pytest.raises(StoreError, match="Choose a period"):
        await shop.call("sales_summary", period="all")
