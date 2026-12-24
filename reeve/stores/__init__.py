"""Stores that Reeve works with directly, without an MCP server in between."""

import hashlib
import json
from contextlib import asynccontextmanager
from dataclasses import dataclass

from mcp import types
from starlette.concurrency import run_in_threadpool

from reeve.coordination import Leadership
from reeve.stores import woocommerce
from reeve.stores.details import StoreDetails
from reeve.stores.toolbox import Preview, StoreError, Toolbox


@dataclass(frozen=True)
class Platform:
    label: str
    client: type
    tools: Toolbox


PLATFORMS = {"woocommerce": Platform("WooCommerce", woocommerce.WooCommerce, woocommerce.tools)}


@asynccontextmanager
async def one_at_a_time(db, name: str, seconds: float):
    """Keep a change from running twice at once, in any copy of Reeve.

    `seconds` must be longer than a call may take, so a repeat always sees what the
    first one did. When the outcome is unknown the lease is kept until it runs out. A repeated request
    then has to wait until the store can show whether the first one worked.
    """
    lease = Leadership(db, hashlib.sha256(name.encode()).hexdigest()[:48], seconds)
    if not await run_in_threadpool(lease.acquire):
        raise StoreError(
            "Another change here is still running, or ended without a clear result. Wait a "
            "minute, then read the current state before trying again."
        )
    try:
        yield
    except StoreError as error:
        if not error.uncertain:
            await run_in_threadpool(lease.release)
        raise
    await run_in_threadpool(lease.release)


class StoreSession:
    """A store that answers like a connected MCP server, for the length of one call."""

    def __init__(self, platform: Platform, store):
        self.platform, self.store = platform, store

    @property
    def sent_change(self) -> bool:
        return self.store.sent_change

    async def preview(self, name: str, arguments: dict):
        return await self.platform.tools.preview(self.store, name, arguments)

    async def call_tool(self, name: str, arguments: dict) -> types.CallToolResult:
        result = await self.platform.tools.call(self.store, name, arguments)
        text = json.dumps(result, ensure_ascii=False)
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=text)], structured_content=result
        )


__all__ = ["PLATFORMS", "Preview", "StoreDetails", "StoreError", "StoreSession", "one_at_a_time"]
