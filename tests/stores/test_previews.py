"""What a reviewer reads before approving a change, and the numbers rules get."""

from decimal import Decimal

import pytest

from reeve.stores.toolbox import StoreError
from reeve.stores.woocommerce import tools
from tests.stores.shop import Shop, order, product

COUPON = {
    "id": 4,
    "code": "monsoon",
    "discount_type": "percent",
    "amount": "10.00",
    "date_expires": "2027-01-01T00:00:00",
}
SHOP = {
    "GET products/7": product(sale_price="250.00", price="250.00"),
    "GET orders/42": order(),
    "GET orders/42/refunds": lambda request: [],
    "GET payment_gateways/stripe": {"method_supports": ["refunds"]},
    "GET coupons/4": COUPON,
}


async def preview(tool, answers=None, /, **arguments):
    shop = Shop(SHOP | (answers or {}))
    result = await tools.preview(shop.client(), tool, arguments)
    # Looking ahead never changes anything.
    assert shop.changes == []
    return result


def lines(result):
    return [(item["label"], item["from"], item["to"]) for item in result.changes]


async def test_every_change_can_be_previewed():
    assert {tool.name for tool in tools if tool.changes} == {
        "create_product",
        "update_product",
        "update_stock",
        "update_order_status",
        "add_order_note",
        "refund_order",
        "create_coupon",
        "update_coupon",
    }


async def test_new_products_show_everything_that_was_asked():
    result = await preview(
        "create_product", name="Tea", price="250", sku="T", status="publish", description="Dark"
    )
    assert result.title == "Publish Tea at 250 INR"
    assert lines(result) == [
        ("Price", None, "250 INR"),
        ("SKU", None, "T"),
        ("Description", None, "Dark"),
    ]
    assert result.amount is None and result.percent is None


@pytest.mark.parametrize(
    ("asked", "shown", "percent"),
    [
        # Customers pay 250 now, because of the sale.
        ({"sale_price": "200.00"}, [("Sale price", "250.00", "200.00")], "20"),
        ({"sale_price": ""}, [("Sale price", "250.00", None)], "20"),
        ({"regular_price": "900.00"}, [("Regular price", "300.00", "900.00")], "0"),
        ({"name": "Black tea"}, [("Name", "Assam tea", "Black tea")], None),
        ({"status": "draft"}, [("Status", "publish", "draft")], None),
    ],
)
async def test_price_changes_are_measured_by_what_customers_pay(asked, shown, percent):
    result = await preview("update_product", product_id=7, **asked)
    assert result.title == "Update Assam tea (product 7)" and lines(result) == shown
    assert result.percent == (None if percent is None else Decimal(percent))


async def test_stock_changes_show_both_numbers():
    result = await preview("update_stock", product_id=7, quantity=3, current_quantity=12)
    assert lines(result) == [("In stock", "12", "3")] and result.percent == 75
    uncounted = {"GET products/7": product(manage_stock=False)}
    result = await preview(
        "update_stock", uncounted, product_id=7, quantity=3, current_quantity=None
    )
    assert lines(result) == [("In stock", "not counted", "3")] and result.percent is None


async def test_refunds_say_where_the_money_goes_and_what_they_cover():
    result = await preview(
        "refund_order",
        order_id=42,
        amount="330",
        already_refunded="0",
        send_money=True,
        items=[{"line_item_id": 1}],
        restock=True,
        reason="Torn box",
    )
    assert result.title == "Refund 330.00 INR on order 1042"
    assert lines(result) == [
        ("Refunded, of 1150.00 INR", "0.00", "330.00"),
        ("Covers", None, "1 x Assam tea"),
    ]
    assert result.notes == (
        "The money goes back through Card. This cannot be undone.",
        "The items go back into stock.",
        "The customer can see the reason: Torn box",
    )
    assert result.amount == 330 and result.percent == Decimal("28.70")
    recorded = await preview(
        "refund_order", order_id=42, amount="1150", already_refunded="0", send_money=False
    )
    assert recorded.notes == ("This only records the refund. No money moves.",)
    assert "1 x Courier" in recorded.changes[1]["to"] and recorded.percent == 100


async def test_messages_to_customers_are_pointed_out():
    status = await preview("update_order_status", order_id=42, status="completed")
    assert lines(status) == [("Status", "processing", "completed")]
    assert "may email the customer" in status.notes[0]
    note = await preview("add_order_note", order_id=42, note=" On its way ", email_customer=True)
    assert lines(note) == [("Note", None, "On its way")]
    assert "gets this by email" in note.notes[0]


async def test_coupons_count_as_percent_or_money():
    percent = await preview("create_coupon", code="X", discount_type="percent", amount="15")
    assert percent.title == "Create coupon X: 15% off"
    assert percent.percent == 15 and percent.amount is None
    assert percent.notes == ("It never expires and has no limit on uses.",)
    fixed = await preview(
        "create_coupon", code="X", discount_type="fixed_cart", amount="200", last_day="2027-01-31"
    )
    assert fixed.amount == 200 and fixed.percent is None and fixed.notes == ()
    changed = await preview("update_coupon", coupon_id=4, amount="40", last_day="2027-01-31")
    assert lines(changed) == [
        ("Discount", "10.00", "40"),
        ("Stops working at", "2027-01-01T00:00:00", "2027-02-01T00:00:00"),
    ]
    # Extending a coupon is as big as the discount it keeps giving.
    extended = await preview("update_coupon", coupon_id=4, last_day="2027-01-31")
    assert extended.percent == 10


@pytest.mark.parametrize(
    ("name", "arguments", "message"),
    [
        ("create_product", {"name": "Tea", "price": "1.005"}, "decimal places"),
        ("update_product", {"product_id": 7}, "Say what to change"),
        (
            "update_stock",
            {"product_id": 7, "quantity": 3, "current_quantity": 11},
            "stock changed",
        ),
        ("update_order_status", {"order_id": 42, "status": "refunded"}, "refund_order"),
        (
            "refund_order",
            {"order_id": 42, "amount": "2000", "already_refunded": "0", "send_money": False},
            "more than is left",
        ),
        (
            "create_coupon",
            {"code": "X", "discount_type": "percent", "amount": "150"},
            "more than 100",
        ),
        ("update_coupon", {"coupon_id": 4}, "Say what to change"),
    ],
)
async def test_what_cannot_work_is_refused_before_anyone_is_asked(name, arguments, message):
    with pytest.raises(StoreError, match=message):
        await preview(name, **arguments)
