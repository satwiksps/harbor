"""Who the customers are.

Everything here is marked personal, so an administrator can let a team look up orders
without also giving it names and addresses.
"""

import asyncio
from typing import Annotated, Any

from pydantic import Field

from reeve.stores.toolbox import Toolbox
from reeve.stores.woocommerce.arguments import Id, Page, PageSize, Search
from reeve.stores.woocommerce.client import WooCommerce, pick, plain_text, record

tools = Toolbox()

FIELDS = ("id", "first_name", "last_name", "email", "date_created", "is_paying_customer")
ADDRESS = (
    "first_name",
    "last_name",
    "company",
    "address_1",
    "address_2",
    "city",
    "state",
    "postcode",
    "country",
    "phone",
)


def address(item: dict, name: str) -> dict[str, Any]:
    value = item.get(name)
    if not isinstance(value, dict):
        return {}
    return {key: text for key, text in pick(value, *ADDRESS).items() if text}


@tools.tool(personal=True)
async def list_customers(
    store: WooCommerce,
    search: Annotated[Search, Field(description="Name or email")] = "",
    page: Page = 1,
    per_page: PageSize = 20,
) -> dict[str, Any]:
    """List people with an account in the store, newest first. People who checked out as guests are not here; find their orders with list_orders."""
    params = {"_fields": ",".join(FIELDS), "orderby": "registered_date", "order": "desc"}
    params |= {"search": search} if search else {}
    items, position = await store.page("customers", page, per_page, params)
    return {"customers": [pick(record(item), *FIELDS) for item in items], **position}


@tools.tool(personal=True)
async def get_customer(store: WooCommerce, customer_id: Id) -> dict[str, Any]:
    """Read a customer's name, contact details, addresses and number of orders."""
    fields = ",".join((*FIELDS, "billing", "shipping"))
    item, (_, orders) = await asyncio.gather(
        store.get(f"customers/{customer_id}", {"_fields": fields}),
        store.page("orders", 1, 1, {"customer": customer_id, "_fields": "id"}),
    )
    return {
        **pick(record(item, customer_id), *FIELDS),
        "billing": address(item, "billing"),
        "shipping": address(item, "shipping"),
        "orders": orders["total"],
    }


@tools.tool(personal=True)
async def get_order_customer(store: WooCommerce, order_id: Id) -> dict[str, Any]:
    """Read who placed an order: name, email, phone, addresses, and the note they left."""
    fields = "id,number,customer_id,customer_note,billing,shipping"
    item = record(await store.get(f"orders/{order_id}", {"_fields": fields}), order_id)
    billing = item.get("billing") if isinstance(item.get("billing"), dict) else {}
    return {
        **pick(item, "id", "number"),
        # Zero means the customer checked out as a guest.
        "customer_id": item.get("customer_id") or None,
        "email": billing.get("email", ""),
        "billing": address(item, "billing"),
        "shipping": address(item, "shipping"),
        "customer_note": plain_text(item.get("customer_note"), 2000),
    }
