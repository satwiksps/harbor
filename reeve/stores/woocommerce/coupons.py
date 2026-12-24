"""Coupons."""

from datetime import date, datetime, time, timedelta
from typing import Annotated, Any, Literal

from pydantic import Field

from reeve.stores.money import read_amount
from reeve.stores.toolbox import StoreError, Toolbox
from reeve.stores.woocommerce.arguments import Amount, Id, Page, PageSize, Search
from reeve.stores.woocommerce.client import (
    WooCommerce,
    confirmed,
    difference,
    in_words,
    pick,
    record,
)

tools = Toolbox()

FIELDS = (
    "id",
    "code",
    "status",
    "discount_type",
    "amount",
    "description",
    "minimum_amount",
    "usage_count",
    "usage_limit",
    "usage_limit_per_user",
)
Discount = Annotated[
    Literal["percent", "fixed_cart", "fixed_product"],
    Field(description="A percentage, an amount off the cart, or an amount off each product"),
]
CouponDay = Annotated[
    date | None, Field(description="Last day it works, as YYYY-MM-DD on the store's calendar")
]
Limit = Annotated[int | None, Field(ge=1, le=1_000_000)]


def described(item: dict) -> dict[str, Any]:
    # The store keeps the moment a coupon stops working, which is easy to misread as its last day.
    return {**pick(record(item), *FIELDS), "stops_at": item.get("date_expires")}


def check_amount(store: WooCommerce, kind: str | None, amount: str) -> str:
    # Percentages may have decimals even where the currency does not.
    value = read_amount(amount, 2 if kind == "percent" else store.details.decimals)
    if kind == "percent" and value > 100:
        raise StoreError("A percentage cannot be more than 100")
    return amount.strip()


def expiry(last_day: date) -> str:
    return datetime.combine(last_day + timedelta(days=1), time.min).isoformat()


@tools.tool()
async def list_coupons(
    store: WooCommerce, search: Search = "", page: Page = 1, per_page: PageSize = 20
) -> dict[str, Any]:
    """List coupons with their discount, limits and how often they were used. A coupon works until stops_at, in the store's time."""
    params = {"_fields": ",".join((*FIELDS, "date_expires"))}
    params |= {"search": search} if search else {}
    items, position = await store.page("coupons", page, per_page, params)
    return {
        "coupons": [described(item) for item in items],
        **position,
        "currency": store.details.currency,
        "timezone": store.details.timezone,
    }


@tools.tool(changes=True)
async def create_coupon(
    store: WooCommerce,
    code: Annotated[str, Field(min_length=1, max_length=100, pattern=r"^\S+$")],
    discount_type: Discount,
    amount: Annotated[Amount, Field(description="10 means 10% or 10.00, by discount_type")],
    last_day: CouponDay = None,
    usage_limit: Annotated[Limit, Field(description="Uses in total")] = None,
    usage_limit_per_customer: Limit = None,
    minimum_spend: Amount | None = None,
    description: Annotated[str, Field(max_length=500, description="Only the team sees this")] = "",
) -> dict[str, Any]:
    """Create a coupon that customers can use straight away. Without last_day and usage_limit it works forever and for everyone."""
    body = {
        "code": code,
        "discount_type": discount_type,
        "amount": check_amount(store, discount_type, amount),
        "description": description,
    }
    if last_day:
        body["date_expires"] = expiry(last_day)
    if usage_limit:
        body["usage_limit"] = usage_limit
    if usage_limit_per_customer:
        body["usage_limit_per_user"] = usage_limit_per_customer
    if minimum_spend:
        read_amount(minimum_spend, store.details.decimals)
        body["minimum_amount"] = minimum_spend.strip()
    item = described(confirmed(await store.send("POST", "coupons", body)))
    return {
        "summary": f"Created coupon {item.get('code')}: {worth(item, store.details.currency)}.",
        **item,
    }


@tools.tool(changes=True)
async def update_coupon(
    store: WooCommerce,
    coupon_id: Id,
    amount: Amount | None = None,
    last_day: CouponDay = None,
    usage_limit: Annotated[Limit, Field(description="Uses in total")] = None,
    description: Annotated[str | None, Field(max_length=500)] = None,
) -> dict[str, Any]:
    """Change a coupon's discount, last day or limit. Leave out what should stay the same. To end a coupon now, set last_day to yesterday."""
    names = {"_fields": ",".join((*FIELDS, "date_expires"))}
    before = described(record(await store.get(f"coupons/{coupon_id}", names), coupon_id))
    body = {}
    if amount is not None:
        body["amount"] = check_amount(store, before.get("discount_type"), amount)
    if last_day:
        body["date_expires"] = expiry(last_day)
    if usage_limit:
        body["usage_limit"] = usage_limit
    if description is not None:
        body["description"] = description
    if not body:
        raise StoreError("Say what to change")
    after = described(confirmed(await store.send("PUT", f"coupons/{coupon_id}", body), coupon_id))
    changed = difference(before, after, ("amount", "stops_at", "usage_limit", "description"))
    return {
        "summary": f"Updated coupon {after.get('code')}: {in_words(changed)}.",
        "changed": changed,
        **after,
    }


def worth(item: dict, currency: str) -> str:
    match item.get("discount_type"):
        case "percent":
            return f"{item.get('amount')}% off"
        case "fixed_product":
            return f"{item.get('amount')} {currency} off each product"
    return f"{item.get('amount')} {currency} off the cart"
