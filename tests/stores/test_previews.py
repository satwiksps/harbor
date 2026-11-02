"""What a reviewer reads before approving a change, and the numbers rules get."""

from decimal import Decimal

import pytest

from reeve.stores.woocommerce import tools
from tests.stores.shop import Shop, order, product

SHOP = {
    "GET products/7": product(sale_price="250.00", price="250.00"),
    "GET orders/42": order(),
    "GET orders/42/refunds": lambda request: [],
    "GET payment_gateways/stripe": {"method_supports": ["refunds"]},
}


async def preview(tool, answers=None, /, **arguments):
    shop = Shop(SHOP | (answers or {}))
    result = await tools.preview(shop.client(), tool, arguments)
    # Looking ahead never changes anything.
    assert shop.changes == []
    return result


def lines(result):
    return [(item["label"], item["from"], item["to"]) for item in result.changes]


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


async def test_messages_to_customers_are_pointed_out():
    status = await preview("update_order_status", order_id=42, status="completed")
    assert lines(status) == [("Status", "processing", "completed")]
    assert "may email the customer" in status.notes[0]
    note = await preview("add_order_note", order_id=42, note=" On its way ", email_customer=True)
    assert lines(note) == [("Note", None, "On its way")]
    assert "gets this by email" in note.notes[0]
