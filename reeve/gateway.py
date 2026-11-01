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
from starlette.concurrency import run_in_threadpool

from reeve.approvals import (
    Approvals,
    Finished,
    NoLongerAllowed,
    PreviewChanged,
    TooManyWaiting,
    current_status,
)
from reeve.catalog import CatalogEntry
from reeve.models import Approval, Audit, SavedRule, Upstream, now, uid
from reeve.network import SafeTransport, validate_url
from reeve.policy import Policy
from reeve.rules import Call
from reeve.security import Principal, refresh_principal
from reeve.stores import (
    PLATFORMS,
    Preview,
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
# Marks a result that is a ticket. Only Reeve sets it: other servers' own are removed.
APPROVAL_MARK = "reeve/approval"
CHECK_APPROVAL = types.Tool.model_validate(
    {
        "name": "reeve_check_approval",
        "description": (
            "Find out what happened to a request that waits for approval, and get its result "
            "once a person approved it. Waits up to wait_seconds for an answer. People can "
            "take minutes or hours, so tell them it is waiting instead of asking many times."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "approval_id": {"type": "string", "maxLength": 36},
                "wait_seconds": {"type": "integer", "minimum": 0, "maximum": 25, "default": 20},
            },
            "required": ["approval_id"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True},
    }
)
# Every check makes the store start WordPress, so leave a healthy one alone for a while.
STORE_CHECK, STORE_RETRY = timedelta(minutes=5), timedelta(seconds=30)


def tool_alias(slug: str, original: str) -> str:
    readable = re.sub(r"[^A-Za-z0-9_]", "_", original)[:24]
    suffix = hashlib.sha256(original.encode()).hexdigest()[:8]
    return f"{slug[:24]}__{readable}_{suffix}"


def credential_owner(upstream_id: str) -> str:
    return f"connection:{upstream_id}"


def allowed(principal, upstream, tool) -> bool:
    if principal.read_only and not reads_only(upstream, tool):
        return False
    return principal.role == "admin" or upstream.permissions.get(tool["name"]) == "read"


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
    approval: Approval | None = None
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


def text_result(message: str, details: dict | None = None, mark: str | None = None):
    result = types.CallToolResult(
        content=[types.TextContent(type="text", text=message)], structured_content=details
    )
    if mark:
        result.meta = {APPROVAL_MARK: mark}
    return result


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
    def __init__(self, db, settings, vault, approvals=None):
        self.db, self.settings, self.vault = db, settings, vault
        self.policy = Policy(db)
        self.approvals = approvals or Approvals(db, settings)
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
                    if not allowed(principal, upstream, tool):
                        continue
                    value = dict(tool)
                    value["name"] = tool_alias(upstream.slug, tool["name"])
                    value["description"] = f"[{upstream.name}] {tool.get('description', '')}"[:4000]
                    if not reads_only(upstream, tool):
                        # The answer can be a ticket, which would not match this schema.
                        # Reeve still checks the server's own answers against it.
                        value.pop("outputSchema", None)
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
        if self.may_need_approval(tools):
            tools = [*tools, CHECK_APPROVAL]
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

    def may_need_approval(self, tools) -> bool:
        if not tools or any(not tool.annotations.read_only_hint for tool in tools):
            return bool(tools)
        with self.db.session() as session:
            rules = session.scalars(select(SavedRule.rule)).all()
        return any(rule["effect"] == "ask" and rule["enabled"] for rule in rules)

    async def check_approval(self, principal, arguments):
        """Tell an AI client what became of its request."""
        try:
            await self.schema_checks.validate(CHECK_APPROVAL.input_schema, arguments)
        except (jsonschema.ValidationError, jsonschema.SchemaError, ValueError):
            return tool_error("Give the approval_id you received, and nothing else")
        deadline = time.monotonic() + arguments.get("wait_seconds", 20)
        while True:
            try:
                approval = await run_in_threadpool(
                    self.approvals.find, arguments["approval_id"], principal
                )
            except HTTPException as exc:
                return tool_error(exc.detail)
            status = current_status(approval)
            if status not in {"waiting", "running"} or time.monotonic() >= deadline:
                break
            await asyncio.sleep(1)
        details = {"approval_id": approval.id, "status": status, "title": approval.title}
        person = approval.decided_by_name
        match status:
            case "waiting":
                return text_result(
                    f"Still waiting for a person to decide: {approval.title}. Nothing has "
                    "changed yet.",
                    details,
                )
            case "running":
                return text_result(f"{person} approved this and it is running now.", details)
            case "done" | "failed" if approval.result:
                result = types.CallToolResult.model_validate(approval.result)
                result.content.insert(
                    0, types.TextContent(type="text", text=f"{person} approved this.")
                )
                return result
            case "done" | "failed":
                return text_result(f"This is {status}. Its details are no longer kept.", details)
            case "rejected":
                why = f" Reason: {approval.reason}" if approval.reason else ""
                return text_result(
                    f"{person} turned this down. Nothing changed.{why} Do not send it again "
                    "unless you are asked to.",
                    details,
                )
            case "expired":
                return text_result("Nobody decided in time. Nothing changed.", details)
        return tool_error(
            f"{person} approved this, but the outcome is unknown. Check the current state "
            "before anything is repeated."
        )

    async def call_handler(self, ctx, params):
        headers = ctx.request.headers
        if params.name == CHECK_APPROVAL.name:
            return await self.check_approval(
                ctx.request.scope["reeve.principal"], params.arguments or {}
            )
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
        """Make a call, or turn it into a request that waits for a person."""
        attempt = Attempt(principal, name, arguments, expected_target, require_read)
        return await self._execute(attempt, request_id)

    async def run_approved(self, approval) -> Finished:
        """Make the call a person approved, with the access of whoever asked for it."""
        try:
            requester = self.approvals.requester(approval)
        except NoLongerAllowed as exc:
            refused = tool_error(f"{exc}. Nothing has changed.")
            return Finished("failed", refused.model_dump(mode="json", by_alias=True))
        attempt = Attempt(
            requester,
            approval.public_name,
            approval.arguments,
            approval.target_hash,
            approval=approval,
        )
        result = await self._execute(attempt)
        if attempt.outcome == "success":
            status = "done"
        else:
            status = "unclear" if attempt.may_have_changed() else "failed"
        return Finished(status, result.model_dump(mode="json", by_alias=True, exclude_none=True))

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
                    tool=tool["name"][:128] if tool else None,
                    changes=bool(tool) and not reads_only(upstream, tool),
                    approval_id=attempt.approval.id if attempt.approval else None,
                    approved_by=attempt.approval.decided_by_name if attempt.approval else None,
                    client=attempt.principal.client,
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
        except PreviewChanged:
            attempt.end("denied", "The store changed since the review")
            raise
        except (HTTPException, NoLongerAllowed):
            return attempt.end("denied", "User access changed while the call was waiting.")
        except TimeoutError:
            return attempt.end("timeout", "Upstream deadline exceeded.")
        except asyncio.CancelledError:
            attempt.end("cancelled", "Client disconnected or request was cancelled.")
            raise
        except StoreError as exc:
            # A change that may have happened counts towards daily limits, so tell them apart.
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
        if not upstream or not upstream.enabled or not allowed(principal, upstream, tool):
            raise Refused("denied", "Tool is unavailable or not permitted for this user")

    async def _call(self, attempt, upstream_id):
        """Everything between getting a free slot and returning the result."""
        # Waiting for the slot took time. Look at the person and the connection again.
        attempt.principal = self.current_access(attempt)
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
            attempt.principal = self.current_access(attempt)
            upstream, tool = self.lookup(attempt.name)
            if target_hash(upstream, tool) != target or not allowed(
                attempt.principal, upstream, tool
            ):
                raise Refused(
                    "denied", "Connection or permissions changed before the tool could run"
                )
            preview = await self.look_ahead(attempt.client, tool, attempt.arguments)
            approval = attempt.approval
            # What runs is what a person saw, including the values it replaces.
            if approval and (preview.title, list(preview.changes)) != (
                approval.title,
                approval.changes,
            ):
                raise PreviewChanged(preview)
            decision = self.judge(attempt, upstream, tool, preview)
            if decision.effect == "block":
                raise Refused(
                    "denied", f'Blocked by the rule "{decision.rules[0]}". Nothing has changed.'
                )
            if approval and decision.second_person and approval.decided_by == approval.user_id:
                # The rule can be newer than the request.
                raise Refused(
                    "denied", "A rule asks for a second person. Someone else has to approve this."
                )
            if decision.effect == "ask" and not approval:
                return await self.ask(attempt, upstream, tool, target, preview, decision)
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
        result.meta = {
            key: value for key, value in (result.meta or {}).items() if key != APPROVAL_MARK
        } or None
        if not result.is_error:
            attempt.outcome = "success"
            return result
        attempt.end("tool_error", "Upstream tool returned an error.")
        if attempt.write_dispatched:
            result.content.append(types.TextContent(type="text", text=attempt.error))
        return result

    def current_access(self, attempt):
        if attempt.approval:
            return self.approvals.requester(attempt.approval)
        return refresh_principal(self.db, attempt.principal)

    async def look_ahead(self, client, tool, arguments) -> Preview:
        """Describe a call to the person who may have to approve it."""
        preview = getattr(client, "preview", None)
        described = await preview(tool["name"], arguments) if preview else None
        return described or Preview(f"Run {tool['name']}")

    def judge(self, attempt, upstream, tool, preview):
        details = StoreDetails.load(upstream.details)
        call = Call(
            attempt.principal.id,
            attempt.principal.role,
            upstream.id,
            tool["name"],
            not reads_only(upstream, tool),
            preview.amount,
            details.currency if details and preview.amount is not None else None,
            preview.percent,
        )
        # Saved before the rules are applied, so that of two simultaneous calls at least
        # one sees the other in the daily total.
        with self.db.session() as session:
            row = session.get(Audit, attempt.audit_id)
            row.amount, row.currency, row.percent = call.amount, call.currency, call.percent
            if call.changes:
                row.title = preview.title[:300]
        decision = self.policy.decide(call, upstream, attempt.audit_id)
        if decision.rules:
            with self.db.session() as session:
                session.get(Audit, attempt.audit_id).rule = ", ".join(decision.rules)[:300]
        return decision

    async def ask(self, attempt, upstream, tool, target, preview, decision):
        try:
            approval_id = await run_in_threadpool(
                self.approvals.request, attempt, upstream, tool, target, preview, decision
            )
        except TooManyWaiting as exc:
            raise Refused("denied", str(exc)) from None
        with self.db.session() as session:
            session.get(Audit, attempt.audit_id).approval_id = approval_id
        attempt.outcome = "waiting"
        link = f"{self.settings.public_url}/#approvals/{approval_id}"
        return text_result(
            f"This waits for approval: {preview.title}. Nothing has changed yet. A person has "
            f"to decide in Reeve: {link}\nTell them, then use {CHECK_APPROVAL.name} with "
            f"approval_id {approval_id} to get the result. Do not send this request again.",
            {
                "status": "waiting_for_approval",
                "approval_id": approval_id,
                "title": preview.title,
                "review_url": link,
            },
            mark=approval_id,
        )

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
