"""Products, prices and stock."""

from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import Field

from reeve.stores.money import percent_change, read_amount, store_amount
from reeve.stores.toolbox import Preview, StoreError, Toolbox, change
from reeve.stores.woocommerce.arguments import Amount, Id, LongText, Name, Page, PageSize, Search
from reeve.stores.woocommerce.client import (
    ANALYTICS,
    WooCommerce,
    confirmed,
    difference,
    in_words,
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
VariationId = Annotated[
    int | None, Field(gt=0, description="Needed when the product has variations")
]
Status = Literal["draft", "pending", "private", "publish"]


def described(item: dict, currency: str) -> dict[str, Any]:
    result = {**pick(record(item), *SUMMARY), "currency": currency}
    if not item.get("manage_stock"):
        result["stock_quantity"] = None
    return result


def target(product_id: int, variation_id: int | None) -> tuple[str, int]:
    """Where a product or one of its variations lives, and which ID to expect back."""
    if variation_id is None:
        return f"products/{product_id}", product_id
    return f"products/{product_id}/variations/{variation_id}", variation_id


async def current(store: WooCommerce, product_id: int, variation_id: int | None) -> dict:
    """Read what a change is about to replace."""
    path, expected_id = target(product_id, variation_id)
    item = record(await store.get(path, FIELDS), expected_id)
    if item.get("type") == "variable" and variation_id is None:
        item["has_variations"] = True
    return item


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


async def preview_product(
    store: WooCommerce, name, price, description, sku, status, stock_quantity
) -> Preview:
    read_amount(price, store.details.decimals, allow_zero=True)
    verb = "Publish" if status == "publish" else "Save a draft of"
    price = f"{price.strip()} {store.details.currency}"
    details = {"Price": price, "SKU": sku.strip(), "In stock": stock_quantity}
    return Preview(
        f"{verb} {name.strip()} at {price}",
        tuple(
            change(label, None, value)
            for label, value in {**details, "Description": description[:500]}.items()
            if value not in (None, "")
        ),
    )


@tools.tool(preview=preview_product)
async def create_product(
    store: WooCommerce,
    name: Name,
    price: Amount,
    description: LongText = "",
    sku: Annotated[str, Field(max_length=100)] = "",
    status: Annotated[
        Literal["draft", "publish"], Field(description="Customers only see published products")
    ] = "draft",
    stock_quantity: Annotated[
        int | None, Field(ge=0, le=1_000_000, description="Leave out to not count stock")
    ] = None,
) -> dict[str, Any]:
    """Add a simple product. It stays a draft unless status is publish. A SKU lets a repeated request be recognized instead of creating the product twice."""
    read_amount(price, store.details.decimals, allow_zero=True)
    body = {"name": name.strip(), "type": "simple", "status": status, "description": description}
    body |= {"regular_price": price.strip()}
    body |= {"sku": sku.strip()} if sku.strip() else {}
    if stock_quantity is not None:
        body |= {"manage_stock": True, "stock_quantity": stock_quantity}
    item = confirmed(await store.send("POST", "products", body))
    result = described(item, store.details.currency)
    state = "Published" if result.get("status") == "publish" else "Saved a draft of"
    return {
        "summary": f"{state} {result.get('name')} at {price.strip()} {store.details.currency} "
        f"(product {result['id']}).",
        **result,
    }


async def prepare_product(store, product_id, variation_id, **asked) -> tuple[dict, dict]:
    """Read the current values and refuse a change that makes no sense for them."""
    asked = {
        field: value if field == "description" else value.strip()
        for field, value in asked.items()
        if value is not None
    }
    if not asked:
        raise StoreError("Say what to change")
    if variation_id is not None and "name" in asked:
        raise StoreError("Variations take their name from the product")
    for field in ("regular_price", "sale_price"):
        if asked.get(field):
            read_amount(asked[field], store.details.decimals, allow_zero=True)
    before = await current(store, product_id, variation_id)
    if before.get("has_variations") and {"regular_price", "sale_price"} & asked.keys():
        raise StoreError(
            "This product has variations with their own prices. Read it, then give a variation_id."
        )
    if asked.get("sale_price"):
        regular = asked.get("regular_price") or before.get("regular_price")
        if store_amount(asked["sale_price"]) >= store_amount(regular):
            raise StoreError("The sale price must be lower than the regular price")
    return asked, before


async def preview_product_change(store: WooCommerce, product_id, variation_id, **asked) -> Preview:
    asked, before = await prepare_product(store, product_id, variation_id, **asked)
    after = {**before, **asked}
    percent = None
    if {"regular_price", "sale_price"} & asked.keys():
        # Customers pay the sale price while there is one.
        paid = after.get("sale_price") or after.get("regular_price")
        percent = percent_change(store_amount(before.get("price")), store_amount(paid))
    label = before.get("name") or before.get("sku") or "variation"
    return Preview(
        f"Update {label} (product {product_id})",
        tuple(
            change(field.replace("_", " ").capitalize(), before.get(field), value[:500])
            for field, value in asked.items()
        ),
        percent=percent,
    )


@tools.tool(preview=preview_product_change)
async def update_product(
    store: WooCommerce,
    product_id: Id,
    variation_id: VariationId = None,
    name: Name | None = None,
    regular_price: Amount | None = None,
    sale_price: Annotated[
        str | None, Field(max_length=20, description="Empty text ends the sale")
    ] = None,
    description: LongText | None = None,
    status: Status | None = None,
) -> dict[str, Any]:
    """Change a product's name, prices, description or status. Leave out what should stay the same. Returns the values before and after."""
    asked, before = await prepare_product(
        store,
        product_id,
        variation_id,
        name=name,
        regular_price=regular_price or None,
        sale_price=sale_price,
        description=description,
        status=status,
    )
    path, expected_id = target(product_id, variation_id)
    after = confirmed(await store.send("PUT", path, asked), expected_id)
    changed = difference(before, after, [name for name in asked if name != "description"])
    words = in_words(changed) if changed or "description" not in asked else ""
    if "description" in asked:
        words = ", ".join(filter(None, [words, "new description"]))
    label = after.get("name") or before.get("name")
    return {
        "summary": f"Updated {label} (product {product_id}): {words}.",
        "changed": changed,
        **described(after, store.details.currency),
    }


async def prepare_stock(store, product_id, quantity, current_quantity, variation_id):
    before = await current(store, product_id, variation_id)
    managed = before.get("manage_stock")
    if managed == "parent":
        raise StoreError("This variation shares its product's stock. Leave variation_id out.")
    if before.get("has_variations") and not managed:
        raise StoreError(
            "This product counts stock per variation. Read it, then give a variation_id."
        )
    known = before.get("stock_quantity") if managed else None
    if known != current_quantity:
        raise StoreError(
            "The stock changed or was read incorrectly. Read the product again before changing it.",
            f"It is now {known if known is not None else 'not counted'}.",
        )
    return before, known


async def preview_stock(
    store: WooCommerce, product_id, quantity, current_quantity, variation_id
) -> Preview:
    before, known = await prepare_stock(store, product_id, quantity, current_quantity, variation_id)
    return Preview(
        f"Set the stock of {before.get('name') or before.get('sku')} (product {product_id})",
        (change("In stock", "not counted" if known is None else known, quantity),),
        percent=None if known is None else percent_change(Decimal(known), Decimal(quantity)),
    )


@tools.tool(preview=preview_stock, one_per=("product_id", "variation_id"))
async def update_stock(
    store: WooCommerce,
    product_id: Id,
    quantity: Annotated[int, Field(ge=0, le=1_000_000, description="The new number in stock")],
    current_quantity: Annotated[
        int | None,
        Field(description="The stock_quantity you last read. Null when stock is not counted"),
    ],
    variation_id: VariationId = None,
) -> dict[str, Any]:
    """Set how many are in stock. The change is refused if the stock is no longer current_quantity, so a sale in the meantime is never overwritten and repeating a request is safe."""
    before, known = await prepare_stock(store, product_id, quantity, current_quantity, variation_id)
    # Sending the difference keeps a sale that happens at this very moment.
    body = (
        {"inventory_delta": quantity - known}
        if known is not None
        else {"manage_stock": True, "stock_quantity": quantity}
    )
    path, expected_id = target(product_id, variation_id)
    after = confirmed(await store.send("PUT", path, body), expected_id)
    if not after.get("manage_stock"):
        raise StoreError("WooCommerce did not count the stock. Turn on stock management in it.")
    label = after.get("name") or before.get("name")
    return {
        "summary": f"Stock of {label} (product {product_id}) went from "
        f"{known if known is not None else 'not counted'} to {after.get('stock_quantity')}.",
        "previous_quantity": known,
        **described(after, store.details.currency),
    }
