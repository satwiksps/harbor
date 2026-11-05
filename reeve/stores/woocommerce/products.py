"""Products, prices and stock."""

from typing import Annotated, Any, Literal

from pydantic import Field

from reeve.stores.toolbox import Toolbox
from reeve.stores.woocommerce.arguments import Id, Page, PageSize, Search
from reeve.stores.woocommerce.client import (
    ANALYTICS,
    WooCommerce,
    pick,
    plain_text,
    record,
    rows,
)

tools = Toolbox()

SUMMARY = (
    "id",
    "name",
    "sku",
    "status",
    "type",
    "price",
    "regular_price",
    "sale_price",
    "manage_stock",
    "stock_quantity",
    "stock_status",
    "permalink",
)
FIELDS = {"_fields": ",".join(SUMMARY)}
DETAIL = (*SUMMARY, "description", "short_description", "categories", "attributes")
VARIATION = (*SUMMARY[:3], *SUMMARY[5:], "attributes")


def described(item: dict, currency: str) -> dict[str, Any]:
    result = {**pick(record(item), *SUMMARY), "currency": currency}
    if not item.get("manage_stock"):
        result["stock_quantity"] = None
    return result


@tools.tool()
async def list_products(
    store: WooCommerce,
    search: Search = "",
    sku: Annotated[str, Field(max_length=100, description="Exact SKU")] = "",
    status: Literal["any", "draft", "pending", "private", "publish"] = "any",
    stock: Literal["any", "instock", "outofstock", "onbackorder"] = "any",
    page: Page = 1,
    per_page: PageSize = 20,
) -> dict[str, Any]:
    """List products with price and stock, newest first. Read total_pages to see if there are more. stock_quantity is null when the store does not count stock for a product."""
    params = {**FIELDS, "orderby": "id", "order": "desc"}
    params |= {"search": search} if search else {}
    params |= {"sku": sku} if sku else {}
    params |= {"status": status} if status != "any" else {}
    params |= {"stock_status": stock} if stock != "any" else {}
    items, position = await store.page("products", page, per_page, params)
    return {
        "products": [described(item, store.details.currency) for item in items],
        **position,
    }


@tools.tool()
async def get_product(store: WooCommerce, product_id: Id) -> dict[str, Any]:
    """Read one product in full, with each variation's own ID, price and stock."""
    item = record(
        await store.get(f"products/{product_id}", {"_fields": ",".join(DETAIL)}), product_id
    )
    result = described(item, store.details.currency)
    for name in ("description", "short_description"):
        result[name] = plain_text(item.get(name), 4000)
    result["categories"] = [category.get("name") for category in rows(item, "categories")]
    if item.get("type") == "variable":
        variations, position = await store.page(
            f"products/{product_id}/variations", 1, 100, {"_fields": ",".join(VARIATION)}
        )
        result["variations"] = [
            {
                **pick(record(variation), *VARIATION),
                "attributes": {
                    str(value.get("name")): value.get("option")
                    for value in rows(variation, "attributes")
                },
            }
            for variation in variations
        ]
        result["variations_total"] = position["total"]
    return result


@tools.tool()
async def list_low_stock(
    store: WooCommerce, page: Page = 1, per_page: PageSize = 20
) -> dict[str, Any]:
    """List products and variations that are at or below the store's low stock level."""
    names = ("id", "parent_id", "name", "stock_quantity", "low_stock_amount")
    items, position = await store.page(
        "products/low-in-stock", page, per_page, {"_fields": ",".join(names)}, api=ANALYTICS
    )
    return {"products": [pick(record(item), *names) for item in items], **position}
