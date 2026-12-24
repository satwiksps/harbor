from contextlib import asynccontextmanager
from typing import Annotated

import pytest
from pydantic import BaseModel, Field

from reeve.stores import PLATFORMS
from reeve.stores.toolbox import Preview, StoreError, Toolbox, change
from reeve.tool_safety import schema_validator


class Item(BaseModel):
    title: str


def sample():
    tools = Toolbox()

    async def look_ahead(store, item_id, items, title):
        return Preview(f"Rename {item_id}", (change("Title", "Old", title),))

    @tools.tool(preview=look_ahead, one_per=("item_id",))
    async def rename(
        store,
        item_id: Annotated[int, Field(gt=0)],
        items: list[Item] | None = None,
        title: str = "none",
    ):
        """Rename an item.

        Second paragraph."""
        return {"item_id": item_id, "title": title, "store": store.name}

    @tools.tool(personal=True)
    async def look_up(store):
        """Look someone up."""
        return {}

    return tools


class Store:
    name = "tea"

    def __init__(self):
        self.held = []

    @asynccontextmanager
    async def one_at_a_time(self, name):
        self.held.append(name)
        yield


def test_signatures_become_schemas_that_simple_clients_can_read():
    rename, look_up = sample().catalog()
    assert rename["description"] == "Rename an item.\n\nSecond paragraph."
    assert rename["annotations"]["readOnlyHint"] is False
    assert look_up["annotations"]["readOnlyHint"] is True
    assert look_up["_meta"] == {"reeve/personal": True}
    schema = rename["inputSchema"]
    assert schema["required"] == ["item_id"] and schema["additionalProperties"] is False
    # References are inlined and generated titles removed, but a field named title stays.
    assert "$defs" not in schema and "$ref" not in str(schema)
    assert set(schema["properties"]) == {"item_id", "items", "title"}
    assert schema["properties"]["items"]["anyOf"][0]["items"]["properties"] == {
        "title": {"type": "string"}
    }


async def test_calls_check_arguments_and_hold_what_they_change():
    tools, store = sample(), Store()
    result = await tools.call(store, "rename", {"item_id": 3, "title": "New"})
    assert result == {"item_id": 3, "title": "New", "store": "tea"}
    assert store.held == ["rename:3"]
    preview = await tools.preview(store, "rename", {"item_id": 3, "title": "New"})
    assert preview.title == "Rename 3"
    assert preview.changes == ({"label": "Title", "from": "Old", "to": "New"},)
    # Looking ahead does not get in the way of a change that is under way.
    assert store.held == ["rename:3"]
    assert await tools.preview(store, "look_up", {}) is None
    for arguments in ({"item_id": 0}, {}, {"item_id": 1, "surprise": True}):
        with pytest.raises(StoreError, match="arguments are invalid"):
            await tools.call(store, "rename", arguments)
    with pytest.raises(StoreError, match="no longer available"):
        await tools.call(store, "missing", {})


@pytest.mark.parametrize("platform", PLATFORMS)
def test_built_in_catalogs_are_safe_to_offer(platform):
    tools = PLATFORMS[platform].tools
    catalog = tools.catalog()
    for tool in catalog:
        schema_validator(tool["inputSchema"])
        assert "$ref" not in str(tool["inputSchema"])
        assert len(tool["description"]) > 30, tool["name"]
    names = {tool["name"] for tool in catalog}
    readable = set(tools.team_reads())
    # Sharing a store with the team never shares a change or a customer's identity.
    changing = {tool["name"] for tool in catalog if not tool["annotations"]["readOnlyHint"]}
    personal = {tool["name"] for tool in catalog if tool["_meta"]["reeve/personal"]}
    assert {"refund_order", "update_stock", "create_product"} <= changing
    assert personal == {"list_customers", "get_customer", "get_order_customer"}
    assert readable == names - changing - personal
