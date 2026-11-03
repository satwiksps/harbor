"""Orders, refunds and sales totals."""

import asyncio
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field

from reeve.stores.details import dates_for
from reeve.stores.money import divide, percent_change, read_amount, show, store_amount
from reeve.stores.toolbox import Preview, StoreError, Toolbox, change
from reeve.stores.woocommerce.arguments import (
    Amount,
    FirstDay,
    Id,
    LastDay,
    Page,
    PageSize,
    Search,
    When,
)
from reeve.stores.woocommerce.client import (
    UNCERTAIN,
    WooCommerce,
    confirmed,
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
LINES = ("line_items", "shipping_lines", "fee_lines")
# Orders in these states never became sales. WooCommerce's own reports skip them too.
NOT_SOLD = {"pending", "failed", "cancelled", "checkout-draft", "trash", "auto-draft"}
SALES_PAGE, SALES_LIMIT = 100, 1000
OrderStatus = Annotated[
    str,
    Field(
        pattern=r"^[a-z0-9-]{1,40}$",
        description="pending, processing, on-hold, completed, cancelled, failed, or one the store added",
    ),
]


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


async def prepare_status(store: WooCommerce, order_id: int, status: str) -> dict:
    if status == "refunded":
        raise StoreError(
            "Use refund_order instead. This status alone would record a refund without returning "
            "any money."
        )
    if status == "trash":
        raise StoreError("Orders cannot be deleted from here")
    fields = {"_fields": ",".join(FIELDS)}
    return record(await store.get(f"orders/{order_id}", fields), order_id)


async def preview_status(store: WooCommerce, order_id, status) -> Preview:
    before = await prepare_status(store, order_id, status)
    return Preview(
        f"Move order {before.get('number', order_id)} to {status}",
        (change("Status", before.get("status"), status),),
        ("WooCommerce may email the customer about it.",),
    )


@tools.tool(preview=preview_status)
async def update_order_status(
    store: WooCommerce, order_id: Id, status: OrderStatus
) -> dict[str, Any]:
    """Move an order to another status. Customers may get an email about it. To return money use refund_order instead."""
    before = await prepare_status(store, order_id, status)
    after = confirmed(await store.send("PUT", f"orders/{order_id}", {"status": status}), order_id)
    if after.get("status") != status:
        raise StoreError(f"The store did not confirm the new status. {UNCERTAIN}", uncertain=True)
    return {
        "summary": f"Order {after.get('number', order_id)} went from {before.get('status')} "
        f"to {status}.",
        "previous_status": before.get("status"),
        **described(after, store.details.decimals),
    }


async def preview_note(store: WooCommerce, order_id, note, email_customer) -> Preview:
    order = record(await store.get(f"orders/{order_id}", {"_fields": "id,number"}), order_id)
    return Preview(
        f"Add a note to order {order.get('number', order_id)}",
        (change("Note", None, note.strip()),),
        (
            "The customer gets this by email and sees it in their order."
            if email_customer
            else "Only the team sees this.",
        ),
    )


@tools.tool(preview=preview_note)
async def add_order_note(
    store: WooCommerce,
    order_id: Id,
    note: Annotated[str, Field(min_length=1, max_length=2000, pattern=r"\S")],
    email_customer: Annotated[
        bool, Field(description="True shows the note to the customer and emails it to them")
    ],
) -> dict[str, Any]:
    """Add a note to an order, for the team only or for the customer as well."""
    item = confirmed(
        await store.send(
            "POST",
            f"orders/{order_id}/notes",
            {"note": note.strip(), "customer_note": email_customer},
        )
    )
    audience = "and sent it to the customer" if email_customer else "for the team"
    return {
        "summary": f"Added a note to order {order_id} {audience}.",
        "order_id": order_id,
        "note_id": item["id"],
        "emailed_customer": email_customer,
    }


class RefundItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    line_item_id: Annotated[int, Field(gt=0, description="From get_order, not a product ID")]
    quantity: Annotated[int, Field(gt=0, le=100_000)] = 1


def earlier_refunds(refunds) -> tuple[Counter, Counter]:
    """How many of each line, and how much of it, earlier refunds already covered."""
    quantities, amounts = Counter(), Counter()
    for refund in refunds if isinstance(refunds, list) else []:
        for line in (line for name in LINES for line in rows(refund, name)):
            origin = next(
                (
                    int(meta["value"])
                    for meta in rows(line, "meta_data")
                    if meta.get("key") == "_refunded_item_id" and str(meta.get("value")).isdigit()
                ),
                None,
            )
            if origin is not None:
                quantities[origin] += abs(int(line.get("quantity") or 0))
                amounts[origin] += abs(store_amount(line.get("total")))
                amounts[origin] += abs(store_amount(line.get("total_tax")))
    return quantities, amounts


def every_line(order: dict) -> list[RefundItem]:
    return [
        RefundItem(line_item_id=line["id"], quantity=int(line.get("quantity") or 1))
        for name in LINES
        for line in rows(order, name)
    ]


def check_items(order: dict, items: list[RefundItem], refunds, amount: Decimal, decimals: int):
    """Refuse a refund for more than the chosen lines still hold."""
    known = {line["id"]: (name, line) for name in LINES for line in rows(order, name)}
    quantities, amounts = earlier_refunds(refunds)
    if len({item.line_item_id for item in items}) != len(items):
        raise StoreError("Name each order line once")
    available = Decimal(0)
    for item in items:
        if item.line_item_id not in known:
            raise StoreError(
                "This order has no such line. Read the order and use its line_item_id values.",
                f"Unknown line: {item.line_item_id}.",
            )
        name, line = known[item.line_item_id]
        ordered = int(line.get("quantity") or 1) if name == "line_items" else 1
        left = ordered - quantities[item.line_item_id]
        if item.quantity > left:
            raise StoreError(
                "That is more than was ordered or is left to refund.",
                f"Line {item.line_item_id} has {left} left.",
            )
        worth = store_amount(line.get("total")) + store_amount(line.get("total_tax"))
        available += min(worth * item.quantity / ordered, worth - amounts[item.line_item_id])
    # Stores round each line and tax by themselves, so allow the smallest coin per line.
    if amount > available + len(items) * Decimal(1).scaleb(-decimals):
        raise StoreError(
            "Those lines are worth less than the amount. Lower it, add lines, or leave items out.",
            f"They come to {show(available, decimals)}.",
        )


def allocate(order: dict, items: list[RefundItem], amount: Decimal, decimals: int) -> list[dict]:
    """Spread a refund over order lines and their taxes, so the store's reports stay right."""
    known = {line["id"]: (name, line) for name in LINES for line in rows(order, name)}
    shares = []
    for item in items:
        name, line = known[item.line_item_id]
        part = Decimal(item.quantity) / int(line.get("quantity") or 1)
        taxes = {
            tax.get("id"): store_amount(tax.get("total")) * part for tax in rows(line, "taxes")
        }
        shares.append((item, name, store_amount(line.get("total")) * part, taxes))
    weights = [value for _, _, net, taxes in shares for value in (net, *taxes.values())]
    if sum(weights) <= 0:
        raise StoreError("Those lines were free, so there is nothing to refund for them")
    parts = iter(divide(amount, weights, decimals))
    lines = []
    for item, name, _, taxes in shares:
        line = {"id": item.line_item_id, "refund_total": float(next(parts))}
        line |= {"quantity": item.quantity} if name == "line_items" else {}
        if taxes:
            line["refund_tax"] = [
                {"id": rate, "refund_total": float(next(parts))} for rate in taxes
            ]
        lines.append(line)
    return lines


async def check_can_send_money(store: WooCommerce, order: dict):
    """Ask before trying: WooCommerce reports an unsupported refund as a server failure."""
    method = order.get("payment_method")
    if not method:
        raise StoreError(
            "This order has no payment method, so no money can be sent back through the store"
        )
    try:
        gateway = await store.get(f"payment_gateways/{method}", {"_fields": "method_supports"})
    except StoreError:
        gateway = {}
    supports = gateway.get("method_supports") if isinstance(gateway, dict) else None
    if not isinstance(supports, list) or "refunds" not in supports:
        raise StoreError(
            "This payment method cannot send money back by itself. Return the money another way, "
            "then record it with send_money set to false.",
            f"Payment method: {plain_text(order.get('payment_method_title'), 100) or method}.",
        )


@dataclass(frozen=True)
class Refund:
    """A refund that passed every check, with what it needs to happen."""

    order: dict
    amount: Decimal
    so_far: Decimal
    total: Decimal
    items: list[RefundItem]

    @property
    def left(self) -> Decimal:
        return self.total - self.so_far - self.amount


async def prepare_refund(
    store: WooCommerce, order_id, amount, already_refunded, send_money, items, restock
) -> Refund:
    decimals = store.details.decimals
    wanted = read_amount(amount, decimals)
    expected = read_amount(already_refunded, decimals, allow_zero=True)
    fields = ",".join(("id", "status", "number", "currency", "total", "refunds", *LINES))
    order, refunds = await asyncio.gather(
        store.get(
            f"orders/{order_id}", {"_fields": f"{fields},payment_method,payment_method_title"}
        ),
        # Several refunds on one order are rare, and one page is far more than enough.
        store.get(
            f"orders/{order_id}/refunds", {"_fields": ",".join(("id", *LINES)), "per_page": 100}
        )
        if items
        else asyncio.sleep(0),
    )
    record(order, order_id)
    total, so_far = store_amount(order.get("total")), refunded(order)
    if so_far != expected:
        raise StoreError(
            "The refunds on this order changed or were read incorrectly. Read the order again "
            "before refunding.",
            f"{show(so_far, decimals)} has been refunded.",
        )
    left = total - so_far
    if wanted > left:
        raise StoreError("That is more than is left to refund.", f"{show(left, decimals)} is left.")
    if items:
        check_items(order, items, refunds, wanted, decimals)
    elif so_far == 0 and wanted == total:
        items = every_line(order)
    if restock and not items:
        raise StoreError("Name the items to put back in stock")
    if send_money:
        await check_can_send_money(store, order)
    return Refund(order, wanted, so_far, total, items or [])


async def preview_refund(
    store: WooCommerce,
    order_id,
    amount,
    already_refunded,
    send_money,
    items,
    restock,
    reason,
) -> Preview:
    refund = await prepare_refund(
        store, order_id, amount, already_refunded, send_money, items, restock
    )
    order, decimals = refund.order, store.details.decimals
    currency = order.get("currency") or store.details.currency
    names = {line["id"]: line for name in LINES for line in rows(order, name)}
    covered = [
        f"{item.quantity} x {line.get('name') or line.get('method_title')}"
        for item in refund.items
        for line in (names[item.line_item_id],)
    ]
    method = plain_text(order.get("payment_method_title"), 100) or "the payment provider"
    notes = [
        f"The money goes back through {method}. This cannot be undone."
        if send_money
        else "This only records the refund. No money moves.",
        "The items go back into stock." if restock else "",
        f"The customer can see the reason: {reason.strip()}" if reason.strip() else "",
    ]
    return Preview(
        f"Refund {show(refund.amount, decimals)} {currency} on order "
        f"{order.get('number', order_id)}",
        (
            change(
                f"Refunded, of {show(refund.total, decimals)} {currency}",
                show(refund.so_far, decimals),
                show(refund.so_far + refund.amount, decimals),
            ),
            *([change("Covers", None, ", ".join(covered)[:500])] if covered else []),
        ),
        tuple(note for note in notes if note),
        amount=refund.amount,
        percent=percent_change(refund.total, refund.total - refund.amount),
    )


@tools.tool(preview=preview_refund, one_per=("order_id",))
async def refund_order(
    store: WooCommerce,
    order_id: Id,
    amount: Annotated[Amount, Field(description="Total to refund, with tax, such as 499.00")],
    already_refunded: Annotated[
        Amount, Field(description="The refunded_total you last read for this order, such as 0.00")
    ],
    send_money: Annotated[
        bool,
        Field(
            description="True returns the money through the payment provider. False only records "
            "a refund that was paid another way"
        ),
    ],
    items: Annotated[
        list[RefundItem] | None,
        Field(
            max_length=100,
            description="Order lines the refund is for, including shipping or fees. Leave out for "
            "a general refund. A full refund covers every line by itself",
        ),
    ] = None,
    restock: Annotated[bool, Field(description="Put the refunded items back in stock")] = False,
    reason: Annotated[str, Field(max_length=500, description="The customer can see this")] = "",
) -> dict[str, Any]:
    """Refund all or part of an order. This cannot be undone. Read the order first. The refund is refused if already_refunded no longer matches, so repeating a request never pays twice."""
    refund = await prepare_refund(
        store, order_id, amount, already_refunded, send_money, items, restock
    )
    order, decimals = refund.order, store.details.decimals
    body = {
        "amount": show(refund.amount, decimals),
        "reason": reason.strip(),
        "api_refund": send_money,
        "api_restock": restock,
        "line_items": allocate(order, refund.items, refund.amount, decimals)
        if refund.items
        else [],
    }
    created = confirmed(await store.send("POST", f"orders/{order_id}/refunds", body))
    currency = order.get("currency") or store.details.currency
    how = "and returned the money" if send_money else "without moving any money"
    return {
        "summary": f"Refunded {body['amount']} {currency} on order "
        f"{order.get('number', order_id)} {how}.",
        "refund_id": created["id"],
        "order_id": order_id,
        "amount": body["amount"],
        "currency": currency,
        "money_returned": send_money,
        "restocked": restock,
        "refunded_total": show(refund.so_far + refund.amount, decimals),
        "refundable": show(refund.left, decimals),
    }


@tools.tool()
async def sales_summary(
    store: WooCommerce,
    period: When = "today",
    first_day: FirstDay = None,
    last_day: LastDay = None,
) -> dict[str, Any]:
    """Add up the store's orders over some days: how many, what they came to, tax, shipping, discounts and refunds. Unpaid, failed and cancelled orders are counted but not added up."""
    if (first_day or last_day) and period == "today":
        period = "all"
    first, last = dates_for(period, first_day, last_day, store.details.zone)
    if not first and not last:
        raise StoreError("Choose a period or dates")
    names = ("status", "currency", "total", "total_tax", "shipping_total", "discount_total")
    params = {
        **between(first, last),
        "_fields": ",".join(("id", *names, "refunds")),
        "orderby": "id",
        "order": "asc",
    }
    orders, position = await store.page("orders", 1, SALES_PAGE, params)
    if position["total"] > SALES_LIMIT:
        raise StoreError(
            "There are too many orders to add up at once. Choose fewer days.",
            f"{position['total']} orders, and the limit is {SALES_LIMIT}.",
        )
    slots = asyncio.Semaphore(3)

    async def more(number):
        async with slots:
            return (await store.page("orders", number, SALES_PAGE, params))[0]

    for items in await asyncio.gather(
        *(more(number) for number in range(2, position["total_pages"] + 1))
    ):
        orders += items
    # An order placed meanwhile can move others to the next page.
    unique = {record(order)["id"]: order for order in orders}.values()
    sums: dict[str, Counter] = {}
    for order in unique:
        if order.get("status") in NOT_SOLD:
            continue
        sales = sums.setdefault(order.get("currency") or store.details.currency, Counter())
        sales["orders"] += 1
        sales["refunds"] += refunded(order)
        for name in names[2:]:
            sales[name] += store_amount(order.get(name))
    decimals = store.details.decimals
    return {
        # A shop that sells in several currencies cannot be added up into one number.
        "sales": [
            {
                "currency": currency,
                "orders": sales["orders"],
                "gross": show(sales["total"], decimals),
                "refunds": show(sales["refunds"], decimals),
                "net": show(sales["total"] - sales["refunds"], decimals),
                "tax_included": show(sales["total_tax"], decimals),
                "shipping_included": show(sales["shipping_total"], decimals),
                "discounts_given": show(sales["discount_total"], decimals),
            }
            for currency, sales in sorted(sums.items())
        ],
        "orders_by_status": dict(Counter(str(order.get("status")) for order in unique)),
        "first_day": first.isoformat() if first else None,
        "last_day": last.isoformat() if last else None,
        "timezone": store.details.timezone,
    }
