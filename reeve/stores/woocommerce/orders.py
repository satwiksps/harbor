"""Orders."""

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Annotated, Any

from pydantic import Field

from reeve.stores.details import dates_for
from reeve.stores.money import show, store_amount
from reeve.stores.toolbox import Toolbox
from reeve.stores.woocommerce.arguments import (
    FirstDay,
    Id,
    LastDay,
    Page,
    PageSize,
    Search,
    When,
)
from reeve.stores.woocommerce.client import (
    WooCommerce,
    pick,
    plain_text,
    record,
    rows,
)

tools = Toolbox()

SUMMARY = (
    "id",
    "number",
    "status",
    "date_created",
    "currency",
    "total",
    "total_tax",
    "shipping_total",
    "discount_total",
    "payment_method_title",
)
FIELDS = (*SUMMARY, "line_items", "shipping", "refunds")


def refunded(item: dict) -> Decimal:
    """Refunds are listed as negative amounts."""
    return sum((-store_amount(refund.get("total")) for refund in rows(item, "refunds")), Decimal(0))


def described(item: dict, decimals: int, expected_id: int | None = None) -> dict[str, Any]:
    """An order without the customer's name, contact details or street address."""
    item = record(item, expected_id)
    shipping = item.get("shipping") if isinstance(item.get("shipping"), dict) else {}
    result = pick(item, *SUMMARY)
    result["refunded_total"] = show(refunded(item), decimals)
    result["line_items"] = [
        {
            "line_item_id": line.get("id"),
            **pick(line, "product_id", "variation_id", "name", "sku", "quantity"),
            **pick(line, "total", "total_tax"),
        }
        for line in rows(item, "line_items")
    ]
    result["delivery_region"] = {name: shipping.get(name, "") for name in ("country", "state")}
    return result


def between(first: date | None, last: date | None) -> dict[str, str]:
    """WooCommerce compares strictly, in the store's own time and to the second."""
    result = {}
    if first:
        result["after"] = (datetime.combine(first, time.min) - timedelta(seconds=1)).isoformat()
    if last:
        result["before"] = datetime.combine(last + timedelta(days=1), time.min).isoformat()
    return result


@tools.tool()
async def list_orders(
    store: WooCommerce,
    period: When = "all",
    first_day: FirstDay = None,
    last_day: LastDay = None,
    status: Annotated[
        str, Field(pattern=r"^[a-z0-9-]{1,40}$", description="any, or one order status")
    ] = "any",
    search: Annotated[
        Search, Field(description="Order number, or a customer's name or email")
    ] = "",
    customer_id: Annotated[int | None, Field(gt=0)] = None,
    page: Page = 1,
    per_page: PageSize = 20,
) -> dict[str, Any]:
    """List orders, newest first, with items, totals and delivery region. Customer names and contact details are left out. Read total_pages to see if there are more, and use sales_summary for totals over many orders."""
    params = {"_fields": ",".join(FIELDS), "orderby": "date", "order": "desc"}
    params |= between(*dates_for(period, first_day, last_day, store.details.zone))
    params |= {"status": status} if status != "any" else {}
    params |= {"search": search} if search else {}
    params |= {"customer": customer_id} if customer_id else {}
    items, position = await store.page("orders", page, per_page, params)
    return {
        "orders": [described(item, store.details.decimals) for item in items],
        **position,
        "timezone": store.details.timezone,
    }


@tools.tool()
async def get_order(store: WooCommerce, order_id: Id) -> dict[str, Any]:
    """Read one order with items, shipping, fees, coupons, and refunds so far. Customer names and contact details are left out."""
    fields = ",".join((*FIELDS, "shipping_lines", "fee_lines", "coupon_lines"))
    item = await store.get(f"orders/{order_id}", {"_fields": fields})
    decimals = store.details.decimals
    result = described(item, decimals, order_id)
    result["refundable"] = show(store_amount(item.get("total")) - refunded(item), decimals)
    result["refunds"] = [
        {
            "id": refund.get("id"),
            "amount": show(-store_amount(refund.get("total")), decimals),
            "reason": plain_text(refund.get("reason")),
        }
        for refund in rows(item, "refunds")
    ]
    for name, title in (("shipping_lines", "method_title"), ("fee_lines", "name")):
        result[name] = [
            {
                "line_item_id": line.get("id"),
                "name": line.get(title),
                **pick(line, "total", "total_tax"),
            }
            for line in rows(item, name)
        ]
    result["coupons"] = [line.get("code") for line in rows(item, "coupon_lines")]
    return {**result, "timezone": store.details.timezone}
