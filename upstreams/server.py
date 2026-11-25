"""Two small MCP services for trying Reeve with something other than a store."""

import hmac
import os
from typing import Annotated, Any, Literal

import uvicorn
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import Field
from starlette.requests import Request
from starlette.responses import JSONResponse

from upstreams.rules import get_policy, quote_shipping, search_policies

READ = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True)


class GatewayOnly:
    """Network policy and a separate bearer secret jointly guard the upstream."""

    def __init__(self, app, token: str):
        if len(token) < 24:
            raise RuntimeError("UPSTREAM_TOKEN must contain at least 24 characters")
        self.app, self.token = app, token

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and not scope["path"].startswith("/health/"):
            headers = dict(scope.get("headers", []))
            authorization = headers.get(b"authorization", b"")
            if not hmac.compare_digest(authorization, ("Bearer " + self.token).encode()):
                await JSONResponse({"detail": "Gateway credential required"}, 401)(
                    scope, receive, send
                )
                return
        await self.app(scope, receive, send)


def build_server(kind: str) -> MCPServer:
    if kind not in {"policies", "shipping"}:
        raise ValueError("UPSTREAM_KIND must be policies or shipping")
    server = MCPServer(f"Reeve {kind}", version="0.1.0")
    if kind == "policies":

        @server.tool(name="get_policy", annotations=READ)
        def policy(topic: Literal["shipping", "returns", "fulfillment"]) -> dict[str, Any]:
            """Read the current versioned store policy for shipping, returns or fulfillment."""
            return get_policy(topic)

        @server.tool(name="search", annotations=READ)
        def search(query: Annotated[str, Field(min_length=1, max_length=200)]) -> dict[str, Any]:
            """Search the sample store's policies by words such as shipping or returns."""
            return search_policies(query)
    else:

        @server.tool(name="quote_shipping", annotations=READ)
        def quote(
            subtotal: Annotated[str, Field(max_length=20)],
            country: Annotated[str, Field(min_length=2, max_length=2)] = "IN",
            state: Annotated[str, Field(min_length=2, max_length=2)] = "KA",
            weight_kg: Annotated[str, Field(min_length=1, max_length=20)] = "0.5",
        ) -> dict[str, Any]:
            """Estimate delivery charge in INR using the sample store rate table. Provide order subtotal and delivery region. Not a live carrier booking."""
            try:
                return quote_shipping(subtotal, country, state, weight_kg)
            except ValueError as exc:
                raise ToolError(str(exc)) from None

        @server.tool(name="search", annotations=READ)
        def search_rates(
            query: Annotated[str, Field(min_length=1, max_length=200)],
        ) -> dict[str, Any]:
            """Look up supported delivery coverage and base rate information."""
            return {
                "query": query,
                "country": "IN",
                "standard_base": "59.00",
                "remote_base": "99.00",
                "currency": "INR",
                "sample_rates": True,
            }

    @server.custom_route("/health/live", methods=["GET"])
    async def live(request: Request):
        return JSONResponse({"status": "ok"})

    @server.custom_route("/health/ready", methods=["GET"])
    async def ready(request: Request):
        return JSONResponse({"status": "ok", "service": kind})

    return server


def create_app(kind: str | None = None, token: str | None = None):
    server = build_server(kind or os.getenv("UPSTREAM_KIND", "policies"))
    app = server.streamable_http_app(stateless_http=True, json_response=True, host="0.0.0.0")
    return GatewayOnly(app, token or os.getenv("UPSTREAM_TOKEN", ""))


if __name__ == "__main__":
    uvicorn.run(create_app(), host="0.0.0.0", port=int(os.getenv("PORT", "8001")), access_log=False)
