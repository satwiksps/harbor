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
