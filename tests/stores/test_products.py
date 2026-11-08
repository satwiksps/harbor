import httpcore2
import pytest

from reeve.stores.toolbox import StoreError
from tests.stores.shop import Shop, product, query, refusal


async def test_lists_translate_filters_and_leave_defaults_out():
    shop = Shop({"GET products": [product(), product(id=8, manage_stock=False)]})
    result = await shop.call("list_products", search="tea", stock="outofstock", per_page=1, page=2)
    assert result["total"] == 2 and result["total_pages"] == 2 and result["page"] == 2
    # A leftover number means nothing when the store does not count stock.
    assert result["products"][0]["stock_quantity"] is None
    assert result["products"][0]["currency"] == "INR"
    sent = query(shop.requests[0])
    assert sent["search"] == "tea" and sent["stock_status"] == "outofstock"
    assert not {"status", "sku"} & sent.keys()


async def test_product_with_variations_lists_what_can_be_changed():
    shop = Shop(
        {
            "GET products/7": product(
                type="variable",
                description="<p>Strong &amp; dark</p><script>x</script>",
                short_description="",
                categories=[{"id": 1, "name": "Tea"}],
            ),
            "GET products/7/variations": [
                {
                    "id": 71,
                    "sku": "ASSAM-S",
                    "price": "100.00",
                    "stock_quantity": 3,
                    "attributes": [{"id": 1, "name": "Size", "option": "Small"}],
                }
            ],
        }
    )
    result = await shop.call("get_product", product_id=7)
    assert result["description"].startswith("Strong & dark") and "<" not in result["description"]
    assert result["categories"] == ["Tea"]
    assert result["variations"][0]["attributes"] == {"Size": "Small"}
    assert result["variations"][0]["id"] == 71


async def test_new_products_stay_hidden_unless_asked():
    shop = Shop({"POST products": product(status="draft", regular_price="250")})
    result = await shop.call("create_product", name=" Assam tea ", price="250")
    assert shop.changes == [
        (
            "POST",
            "products",
            {
                "name": "Assam tea",
                "type": "simple",
                "status": "draft",
                "description": "",
                "regular_price": "250",
            },
        )
    ]
    assert result["summary"] == "Saved a draft of Assam tea at 250 INR (product 7)."

    shop = Shop({"POST products": product()})
    result = await shop.call(
        "create_product", name="Tea", price="300", status="publish", sku="T", stock_quantity=0
    )
    body = shop.changes[0][2]
    assert body["sku"] == "T" and body["manage_stock"] is True and body["stock_quantity"] == 0
    assert result["summary"].startswith("Published Assam tea")


async def test_an_odd_answer_after_creating_is_not_reported_as_failure():
    shop = Shop({"POST products": {"id": "seven"}})
    with pytest.raises(StoreError, match="may have gone through") as error:
        await shop.call("create_product", name="Tea", price="300")
    assert error.value.uncertain


async def test_updates_send_only_what_was_asked_and_report_the_difference():
    shop = Shop(
        {
            "GET products/7": product(),
            "PUT products/7": product(sale_price="250.00", price="250.00"),
        }
    )
    result = await shop.call("update_product", product_id=7, sale_price="250.00")
    assert shop.changes == [("PUT", "products/7", {"sale_price": "250.00"})]
    assert result["changed"] == {"sale_price": {"from": "", "to": "250.00"}}
    assert result["summary"] == ("Updated Assam tea (product 7): sale price from none to 250.00.")


async def test_ending_a_sale_is_not_the_same_as_leaving_it():
    shop = Shop({"GET products/7": product(sale_price="250.00"), "PUT products/7": product()})
    await shop.call("update_product", product_id=7, sale_price="")
    assert shop.changes[0][2] == {"sale_price": ""}


@pytest.mark.parametrize(
    ("arguments", "stored", "message"),
    [
        ({}, {}, "Say what to change"),
        ({"sale_price": "300.00"}, {}, "lower than the regular price"),
        ({"regular_price": "200", "sale_price": "250"}, {}, "lower than the regular price"),
        ({"regular_price": "9.999"}, {}, "decimal places"),
        ({"regular_price": "10"}, {"type": "variable"}, "give a variation_id"),
        ({"name": "Small", "variation_id": 71}, {}, "take their name"),
    ],
)
async def test_updates_that_would_do_nothing_or_harm_are_refused(arguments, stored, message):
    shop = Shop({"GET products/7": product(**stored)})
    with pytest.raises(StoreError, match=message):
        await shop.call("update_product", product_id=7, **arguments)
    assert shop.changes == []


async def test_a_variation_has_its_own_address():
    small = {"id": 71, "sku": "S", "regular_price": "100.00", "price": "100.00"}
    path = "products/7/variations/71"
    shop = Shop({f"GET {path}": small, f"PUT {path}": {**small, "regular_price": "90.00"}})
    result = await shop.call("update_product", product_id=7, variation_id=71, regular_price="90.00")
    assert shop.changes == [("PUT", path, {"regular_price": "90.00"})]
    assert result["changed"]["regular_price"] == {"from": "100.00", "to": "90.00"}


async def test_stock_changes_send_the_difference():
    shop = Shop({"GET products/7": product(), "PUT products/7": product(stock_quantity=40)})
    result = await shop.call("update_stock", product_id=7, quantity=40, current_quantity=12)
    assert shop.changes == [("PUT", "products/7", {"inventory_delta": 28})]
    assert result["summary"] == "Stock of Assam tea (product 7) went from 12 to 40."


async def test_repeating_a_stock_change_is_refused():
    stock = {"now": 12}

    def change(request):
        stock["now"] = 40
        raise httpcore2.ReadTimeout("")

    shop = Shop(
        {
            "GET products/7": lambda request: product(stock_quantity=stock["now"]),
            "PUT products/7": change,
        }
    )
    arguments = {"product_id": 7, "quantity": 40, "current_quantity": 12}
    with pytest.raises(StoreError) as first:
        await shop.call("update_stock", **arguments)
    assert first.value.uncertain
    with pytest.raises(StoreError, match="stock changed") as second:
        await shop.call("update_stock", **arguments)
    assert second.value.detail == "It is now 40." and not second.value.uncertain
    assert len(shop.changes) == 1


async def test_counting_starts_when_stock_was_not_counted():
    shop = Shop(
        {
            "GET products/7": product(manage_stock=False, stock_quantity=None),
            "PUT products/7": product(stock_quantity=5),
        }
    )
    with pytest.raises(StoreError, match="stock changed") as error:
        await shop.call("update_stock", product_id=7, quantity=5, current_quantity=0)
    assert error.value.detail == "It is now not counted."
    result = await shop.call("update_stock", product_id=7, quantity=5, current_quantity=None)
    assert shop.changes == [("PUT", "products/7", {"manage_stock": True, "stock_quantity": 5})]
    assert result["previous_quantity"] is None


@pytest.mark.parametrize(
    ("stored", "variation", "message"),
    [
        ({"type": "variable", "manage_stock": False}, None, "counts stock per variation"),
        ({"id": 71, "manage_stock": "parent"}, 71, "shares its product's stock"),
    ],
)
async def test_stock_is_changed_where_it_is_counted(stored, variation, message):
    path = "products/7" + (f"/variations/{variation}" if variation else "")
    shop = Shop({f"GET {path}": product(**stored)})
    with pytest.raises(StoreError, match=message):
        await shop.call(
            "update_stock",
            product_id=7,
            variation_id=variation,
            quantity=5,
            current_quantity=12,
        )
    assert shop.changes == []


async def test_low_stock_uses_the_level_set_in_the_store():
    # Analytics routes sit beside wc/v3, not under it.
    low = [{"id": 7, "parent_id": 0, "name": "Tea", "stock_quantity": 2, "low_stock_amount": 5}]
    shop = Shop()
    shop.answers["GET wc-analytics/products/low-in-stock"] = low
    assert (await shop.call("list_low_stock"))["products"] == low


async def test_a_different_record_is_not_accepted():
    shop = Shop({"GET products/7": product(id=8)})
    with pytest.raises(StoreError, match="different record"):
        await shop.call("get_product", product_id=7)


async def test_missing_products_are_named_as_missing():
    missing = refusal(404, "woocommerce_rest_product_invalid_id", "Invalid ID.")
    with pytest.raises(StoreError, match="Nothing in the store has that ID"):
        await Shop({"GET products/7": missing}).call("get_product", product_id=7)
