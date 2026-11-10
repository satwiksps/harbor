import asyncio
import hashlib
import json
import re
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import timedelta

import httpx2
import jsonschema
from fastapi import HTTPException
from mcp import Client, types
from mcp.client.streamable_http import streamable_http_client
from mcp.server import Server
from mcp.server.caching import CacheHint
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy import select

from reeve.catalog import CatalogEntry
from reeve.models import Audit, Upstream, now, uid
from reeve.network import SafeTransport, validate_url
from reeve.security import Principal, refresh_principal
from reeve.stores import (
    PLATFORMS,
    StoreDetails,
    StoreError,
    StoreSession,
    one_at_a_time,
)
from reeve.tool_safety import SchemaBoundary, reads_only, redact_credential, target_hash
from reeve.vault import VaultError

UNREADABLE_CREDENTIAL = (
    "The saved credential cannot be read with the current secret key. Enter it again."
)
# Every check makes the store start WordPress, so leave a healthy one alone for a while.
STORE_CHECK, STORE_RETRY = timedelta(minutes=5), timedelta(seconds=30)


def tool_alias(slug: str, original: str) -> str:
    readable = re.sub(r"[^A-Za-z0-9_]", "_", original)[:24]
    suffix = hashlib.sha256(original.encode()).hexdigest()[:8]
    return f"{slug[:24]}__{readable}_{suffix}"


def credential_owner(upstream_id: str) -> str:
    return f"connection:{upstream_id}"


def allowed(principal, upstream, original: str) -> bool:
    return principal.role == "admin" or upstream.permissions.get(original) == "read"


class Refused(Exception):
    """Ends a call before anything was asked of the server."""

    def __init__(self, outcome: str, message: str):
        super().__init__(message)
        self.outcome = outcome


@dataclass
class Attempt:
    """One call on its way through the gateway, and how far it got."""

    principal: Principal
    name: str
    arguments: dict
    expected_target: str | None = None
    require_read: bool = False
    audit_id: str = field(default_factory=uid)
    client: object = None
    credential: object = None
    write_dispatched: bool = False
    # A store said for certain that nothing happened.
    settled: bool = False
    outcome: str = "pending"
    error: str | None = None

    def may_have_changed(self) -> bool:
        # A store session knows whether it got as far as asking for the change.
        return (
            self.write_dispatched and not self.settled and getattr(self.client, "sent_change", True)
        )

    def end(self, outcome: str, message: str):
        if self.may_have_changed():
            message += " A write may have completed; verify the store state before retrying."
        self.outcome, self.error = outcome, message
        return tool_error(message)


def check_due(upstream) -> bool:
    # A store without details never connected, which happens when both start together.
    if upstream.kind == "mcp" or not upstream.last_checked_at or not upstream.details:
        return True
    healthy = upstream.status == "Connected"
    # A new version of Reeve can bring new tools, which should not wait.
    if healthy and upstream.tools != PLATFORMS[upstream.kind].tools.catalog():
        return True
    return now() - upstream.last_checked_at >= (STORE_CHECK if healthy else STORE_RETRY)


def tool_error(message: str):
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=message)], is_error=True
    )


class UpstreamClient(Client):
    async def call_tool(self, name, arguments):
        # Client.call_tool validates arbitrary output schemas on the event loop
        # and may re-list/retry a call. Keep one dispatch and validate the pinned
        # schema in the gateway's killable worker instead.
        result = await self.session.send_request(
            types.CallToolRequest(
                params=types.CallToolRequestParams(name=name, arguments=arguments)
            ),
            types.CallToolResult,
        )
        if result.result_type != "complete":
            raise ValueError("Upstream requested an unsupported tool continuation")
        return result


class Gateway:
    def __init__(self, db, settings, vault):
        self.db, self.settings, self.vault = db, settings, vault
        self.refresh_slots = asyncio.Semaphore(4)
        self.call_slots = {}
        self.refresh_locks = {}
        self.schema_checks = SchemaBoundary()
        self.server = Server(
            "reeve",
            version="0.1.0",
            on_list_tools=self.list_handler,
            on_call_tool=self.call_handler,
            cache_hints={"tools/list": CacheHint(ttl_ms=0, scope="private")},
        )
        from urllib.parse import urlsplit

        hosts = {
            urlsplit(settings.gateway_url).netloc,
            urlsplit(settings.internal_gateway_url).netloc,
        }
        if settings.testing:
            hosts.add("testserver")
        self.mcp_app = self.server.streamable_http_app(
            streamable_http_path="/mcp",
            stateless_http=True,
            json_response=True,
            max_request_body_size=128 * 1024,
            transport_security=TransportSecuritySettings(
                enable_dns_rebinding_protection=True,
                allowed_hosts=sorted(hosts),
                allowed_origins=[settings.public_url],
            ),
        )

    def http_client(self, headers=None):
        return httpx2.AsyncClient(
            headers=headers,
            timeout=httpx2.Timeout(self.settings.tool_timeout_seconds, connect=5),
            transport=SafeTransport(self.settings.internal_hosts),
            trust_env=False,
        )

    def check_store_address(self, url):
        try:
            validate_url(url, self.settings.internal_hosts)
        except ValueError:
            raise StoreError(
                "Reeve needs the store's public HTTPS address, such as https://shop.example.com. "
                "A store on your own network needs its host in REEVE_ALLOWED_INTERNAL_HOSTS."
            ) from None

    async def check_store(self, kind, url, keys) -> StoreDetails:
        """Try a store's address and keys. Raises StoreError with advice when they fail."""
        self.check_store_address(url)
        try:
            async with (
                asyncio.timeout(self.settings.tool_timeout_seconds),
                self.http_client() as http,
            ):
                return await PLATFORMS[kind].client(http, url, keys).check()
        except TimeoutError:
            raise StoreError("The store took too long to answer.") from None

    @asynccontextmanager
    async def connect(self, upstream):
        # The URL, revision and credential come from one row, so a call can never pair
        # a new credential with the endpoint it replaced.
        with self.db.session() as session:
            current = session.get(Upstream, upstream.id)
            if not current or not current.enabled or current.revision != upstream.revision:
                raise ValueError("Connection changed before the call could start")
            sealed = current.credential
        credential = self.vault.open(sealed, credential_owner(upstream.id)) if sealed else None
        if upstream.kind != "mcp":
            self.check_store_address(upstream.url)
            platform, keys = PLATFORMS[upstream.kind], json.loads(credential)
            async with self.http_client() as http:
                store = platform.client(
                    http,
                    upstream.url,
                    keys,
                    StoreDetails.load(upstream.details),
                    lambda name: one_at_a_time(
                        self.db,
                        f"{upstream.id}:{name}",
                        self.settings.tool_timeout_seconds + 30,
                    ),
                )
                yield StoreSession(platform, store), tuple(keys.values())
            return
        validate_url(upstream.url, self.settings.internal_hosts)
        headers = {}
        if upstream.auth_type != "none":
            if not credential:
                raise ValueError("Upstream credential is missing")
            if "\r" in credential or "\n" in credential:
                raise ValueError("Invalid credential header")
            headers["Authorization" if upstream.auth_type == "bearer" else upstream.header_name] = (
                "Bearer " + credential if upstream.auth_type == "bearer" else credential
            )
        async with self.http_client(headers) as http:
            async with UpstreamClient(
                streamable_http_client(upstream.url, http_client=http),
                cache=None,
                read_timeout_seconds=self.settings.tool_timeout_seconds,
            ) as client:
                yield client, credential

    def list_for(self, principal):
        return [entry.tool for entry in self.catalog_for(principal)]

    def catalog_for(self, principal):
        """Keep each permitted schema and its execution binding in one snapshot."""
        tools = []
        with self.db.session() as session:
            upstreams = session.scalars(select(Upstream).where(Upstream.enabled.is_(True))).all()
            for upstream in upstreams:
                for tool in upstream.tools:
                    if not allowed(principal, upstream, tool["name"]):
                        continue
                    value = dict(tool)
                    value["name"] = tool_alias(upstream.slug, tool["name"])
                    value["description"] = f"[{upstream.name}] {tool.get('description', '')}"[:4000]
                    value["annotations"] = {
                        **(value.get("annotations") or {}),
                        "readOnlyHint": reads_only(upstream, tool),
                    }
                    tools.append(CatalogEntry(
                        types.Tool.model_validate(value), target_hash(upstream, tool)
                    ))
        return sorted(tools, key=lambda entry: entry.tool.name)

    def lookup(self, name):
        with self.db.session() as session:
            for upstream in session.scalars(select(Upstream)).all():
                for tool in upstream.tools:
                    if tool_alias(upstream.slug, tool["name"]) == name:
                        return upstream, tool
        return None, None

    async def list_handler(self, ctx, params):
        principal = ctx.request.scope["reeve.principal"]
        tools = self.list_for(principal)
        try:
            offset = int(params.cursor or "0") if params else 0
            if offset < 0:
                raise ValueError()
        except ValueError:
            from mcp.shared.exceptions import MCPError

            raise MCPError(code=-32602, message="Invalid tools cursor") from None
        page = tools[offset : offset + 100]
        return types.ListToolsResult(
            tools=page, next_cursor=str(offset + 100) if offset + 100 < len(tools) else None
        )

    async def call_handler(self, ctx, params):
        headers = ctx.request.headers
        return await self.execute(
            ctx.request.scope["reeve.principal"],
            params.name,
            params.arguments or {},
            str(ctx.request_id or uid()),
            expected_target=headers.get("x-reeve-target"),
            require_read=headers.get("x-reeve-read-only") == "true",
        )

    async def execute(
        self,
        principal,
        name,
        arguments,
        request_id=None,
        expected_target=None,
        require_read=False,
    ):
        """Make a call for a signed-in person or their API key."""
        attempt = Attempt(principal, name, arguments, expected_target, require_read)
        return await self._execute(attempt, request_id)

    async def _execute(self, attempt, request_id=None):
        started = time.monotonic()
        upstream, tool = self.lookup(attempt.name)
        with self.db.session() as session:
            session.add(
                Audit(
                    id=attempt.audit_id,
                    user_id=attempt.principal.id,
                    user_name=attempt.principal.name,
                    user_email=attempt.principal.email,
                    server_id=upstream.id if upstream else None,
                    server_name=upstream.name if upstream else "Unknown",
                    tool_name=attempt.name[:150],
                    request_id=(request_id or uid())[:100],
                    outcome="pending",
                )
            )
        # Until something else is known, an interrupted call counts as failed.
        attempt.outcome = "error"
        try:
            self.check_access(attempt.principal, upstream, tool)
            slot = self.call_slots.setdefault(upstream.id, asyncio.Semaphore(4))
            async with asyncio.timeout(self.settings.tool_timeout_seconds):
                async with slot:
                    return await self._call(attempt, upstream.id)
        except Refused as exc:
            return attempt.end(exc.outcome, str(exc))
        except HTTPException:
            return attempt.end("denied", "User access changed while the call was waiting.")
        except TimeoutError:
            return attempt.end("timeout", "Upstream deadline exceeded.")
        except asyncio.CancelledError:
            attempt.end("cancelled", "Client disconnected or request was cancelled.")
            raise
        except StoreError as exc:
            # A change that may have happened is not the same as one the store refused.
            attempt.outcome = "error" if exc.uncertain else "tool_error"
            # Only the caller sees the store's own words. Activity keeps Reeve's.
            attempt.error = str(exc)
            attempt.settled = not exc.uncertain
            return tool_error(
                redact_credential(f"{exc} {exc.detail}".strip(), attempt.credential)
            )
        except VaultError:
            return attempt.end("error", UNREADABLE_CREDENTIAL)
        except Exception as exc:
            # Exception messages can contain URLs, headers or response data. Do not persist them.
            return attempt.end(
                "error",
                f"Upstream request failed ({type(exc).__name__}). Check server health and credentials.",
            )
        finally:
            with self.db.session() as session:
                row = session.get(Audit, attempt.audit_id)
                row.duration_ms = int((time.monotonic() - started) * 1000)
                row.outcome, row.error = attempt.outcome, attempt.error

    def check_access(self, principal, upstream, tool):
        if not upstream or not upstream.enabled or not allowed(principal, upstream, tool["name"]):
            raise Refused("denied", "Tool is unavailable or not permitted for this user")

    async def _call(self, attempt, upstream_id):
        """Everything between getting a free slot and returning the result."""
        # Waiting for the slot took time. Look at the person and the connection again.
        attempt.principal = refresh_principal(self.db, attempt.principal)
        upstream, tool = self.lookup(attempt.name)
        self.check_access(attempt.principal, upstream, tool)
        if upstream.id != upstream_id:
            raise Refused("denied", "Tool is unavailable or not permitted for this user")
        target = target_hash(upstream, tool)
        if attempt.expected_target and attempt.expected_target != target:
            raise Refused("denied", "Connection or tool changed; request it again")
        if attempt.require_read and not reads_only(upstream, tool):
            raise Refused("denied", "This tool can make changes, so it cannot run as a lookup")
        try:
            await self.schema_checks.validate(tool["inputSchema"], attempt.arguments)
        except (jsonschema.ValidationError, jsonschema.SchemaError, ValueError):
            raise Refused("invalid_arguments", "Tool arguments or schema are invalid") from None
        async with self.connect(upstream) as (attempt.client, attempt.credential):
            # Secret retrieval and the MCP handshake can wait too. Recheck
            # before dispatching an operation to that established connection.
            attempt.principal = refresh_principal(self.db, attempt.principal)
            upstream, tool = self.lookup(attempt.name)
            if target_hash(upstream, tool) != target or not allowed(
                attempt.principal, upstream, tool["name"]
            ):
                raise Refused(
                    "denied", "Connection or permissions changed before the tool could run"
                )
            attempt.write_dispatched = not reads_only(upstream, tool)
            result = await attempt.client.call_tool(tool["name"], attempt.arguments)
        return await self.finish_call(attempt, tool, result)

    async def finish_call(self, attempt, tool, result):
        encoded = result.model_dump_json(by_alias=True)
        if len(encoded.encode()) > 256 * 1024:
            return attempt.end("error", "Tool result exceeded the 256 KiB gateway limit.")
        if not result.is_error and tool.get("outputSchema") is not None:
            try:
                if (
                    result.structured_content is None
                    and "structured_content" not in result.model_fields_set
                ):
                    raise ValueError("Missing structured result")
                await self.schema_checks.validate(tool["outputSchema"], result.structured_content)
            except (jsonschema.ValidationError, jsonschema.SchemaError, ValueError):
                return attempt.end("error", "Upstream result does not match its declared schema.")
        result = types.CallToolResult.model_validate(
            redact_credential(json.loads(encoded), attempt.credential)
        )
        if not result.is_error:
            attempt.outcome = "success"
            return result
        attempt.end("tool_error", "Upstream tool returned an error.")
        if attempt.write_dispatched:
            result.content.append(types.TextContent(type="text", text=attempt.error))
        return result

    async def discover(self, upstream):
        """Read an MCP server's tools and refuse any that Reeve could not run safely."""
        tools, cursor, seen, aliases = [], None, set(), set()
        async with asyncio.timeout(self.settings.discovery_timeout_seconds):
            async with self.connect(upstream) as (client, credential):
                for _ in range(10):
                    page = await client.list_tools(cursor=cursor)
                    for item in page.tools:
                        if item.name in seen:
                            raise ValueError("Duplicate upstream tool names")
                        alias = tool_alias(upstream.slug, item.name)
                        if alias in aliases or (credential and credential in item.name):
                            raise ValueError("Unsafe or ambiguous upstream tool name")
                        aliases.add(alias)
                        seen.add(item.name)
                        value = redact_credential(
                            item.model_dump(by_alias=True, exclude_none=True), credential
                        )
                        await self.schema_checks.check(value["inputSchema"])
                        if value.get("outputSchema") is not None:
                            await self.schema_checks.check(value["outputSchema"])
                        tools.append(value)
                    if not page.next_cursor:
                        break
                    cursor = page.next_cursor
                else:
                    raise ValueError("Too many tool pages")
                if len(tools) > 200 or len(json.dumps(tools)) > 256 * 1024:
                    raise ValueError("Upstream catalog is too large")
        return tools

    async def refresh(self, server_id):
        lock = self.refresh_locks.setdefault(server_id, asyncio.Lock())
        async with lock, self.refresh_slots:
            with self.db.session() as session:
                upstream = session.get(Upstream, server_id)
                if not upstream or not upstream.enabled:
                    return
                revision = upstream.revision
            tools, details, error = [], None, None
            try:
                if upstream.kind == "mcp":
                    tools = await self.discover(upstream)
                else:
                    keys = json.loads(
                        self.vault.open(upstream.credential, credential_owner(upstream.id))
                    )
                    details = (await self.check_store(upstream.kind, upstream.url, keys)).save()
                    tools = PLATFORMS[upstream.kind].tools.catalog()
            except TimeoutError:
                error = "Discovery timed out"
            except StoreError as exc:
                error = f"{exc} {exc.detail}".strip()
            except VaultError:
                error = UNREADABLE_CREDENTIAL
            except Exception as exc:
                error = f"Discovery failed ({type(exc).__name__}); verify endpoint, credentials and protocol"
            with self.db.session() as session:
                current = session.scalar(
                    select(Upstream).where(Upstream.id == server_id).with_for_update()
                )
                if not current or not current.enabled or current.revision != revision:
                    return
                current.last_checked_at = now()
                current.last_error = error
                current.status = "Unreachable" if error else "Connected"
                if not error:
                    current.tools, current.details = tools, details

    async def refresh_all(self):
        """Check the enabled connections that are due and read their current tools."""
        with self.db.session() as session:
            upstreams = session.scalars(select(Upstream).where(Upstream.enabled.is_(True)))
            ids = [upstream.id for upstream in upstreams if check_due(upstream)]
        await asyncio.gather(*(self.refresh(server_id) for server_id in ids))
