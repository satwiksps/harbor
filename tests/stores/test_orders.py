import pytest

from reeve.stores import details as details_module
from reeve.stores.toolbox import StoreError
from tests.stores.shop import Shop, order, query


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
