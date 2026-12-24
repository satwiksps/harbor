import asyncio
import hmac
import itertools
import json
import logging
import re
import unicodedata
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timedelta

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request as StarletteRequest

from reeve.alerts import Alerts, channel_owner
from reeve.approval_routes import approval_routes
from reeve.approvals import Approvals
from reeve.chat import ChatAgent
from reeve.config import Settings, check_secret_key, ensure_secret_key
from reeve.console import Frontend, find_console
from reeve.coordination import RateLimiter
from reeve.db import Database
from reeve.gateway import Gateway, credential_owner
from reeve.jobs import BackgroundJobs
from reeve.models import (
    AlertChannel,
    ApiKey,
    Audit,
    BootstrapState,
    Invite,
    LoginSession,
    OAuthClient,
    Upstream,
    User,
    now,
    uid,
)
from reeve.network import validate_header, validate_url
from reeve.oauth import AppSignIn, client_owner
from reeve.oauth_routes import OPEN_TO_OTHER_SITES, challenge, console_routes, protocol_routes
from reeve.observability import AuditWindow, audit_summary
from reeve.overview import overview
from reeve.schemas import (
    AcceptInvite,
    ChatBody,
    ConfirmBody,
    LoginBody,
    MemberUpdate,
    NewInvite,
    NewKey,
    PasswordBody,
    PermissionUpdate,
    ServerBody,
    ServerUpdate,
    SetupBody,
    StoreBody,
    StoreUpdate,
)
from reeve.security import (
    Principal,
    authenticate,
    check_password,
    csrf,
    digest,
    find_key,
    hash_password,
    random_token,
    refresh_principal,
)
from reeve.setup import code_matches, setup_code, setup_required
from reeve.stores import PLATFORMS, StoreDetails, StoreError
from reeve.tool_safety import reads_only
from reeve.vault import Vault, VaultError

COOKIE = "reeve_session"
logger = logging.getLogger(__name__)
# Uvicorn shows this logger by default; operators need these messages.
console = logging.getLogger("uvicorn.error")


def iso(value):
    return value.isoformat() + "Z" if isinstance(value, datetime) else value


def public_user(user):
    return {
        key: iso(getattr(user, key))
        for key in ("id", "email", "name", "role", "created_at", "active")
    }


def public_key(key):
    return {
        field: iso(getattr(key, field))
        for field in (
            "id",
            "name",
            "prefix",
            "user_id",
            "created_at",
            "expires_at",
            "last_used_at",
            "revoked_at",
            "kind",
            "read_only",
        )
    }


def public_store(server):
    details = StoreDetails.load(server.details)
    return details and {
        "name": details.name,
        "currency": details.currency,
        "timezone": details.timezone,
    }


def public_server(server):
    return {
        "id": server.id,
        "name": server.name,
        "slug": server.slug,
        "kind": server.kind,
        "url": server.url,
        "enabled": server.enabled,
        "status": server.status if server.enabled else "Disabled",
        "auth_type": server.auth_type,
        "header_name": server.header_name,
        "has_credential": bool(server.credential),
        "last_error": server.last_error,
        "last_checked_at": iso(server.last_checked_at),
        "store": public_store(server),
        "tools": [
            {
                "name": tool["name"],
                "description": tool.get("description", ""),
                "inputSchema": tool["inputSchema"],
                "permission": server.permissions.get(tool["name"], "write"),
                "changes": not reads_only(server, tool),
                "personal": server.kind != "mcp" and tool["_meta"]["reeve/personal"],
            }
            for tool in server.tools
        ],
    }


def store_credential(key, secret):
    """Both keys are sealed as one value, so they can never be mixed up between stores."""
    return json.dumps({"key": key, "secret": secret})


def free_slug(session, name):
    """Turn a store's name into an unused prefix for its tools."""
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "-", plain).strip("-0123456789")[:20].strip("-") or "store"
    taken = set(session.scalars(select(Upstream.slug)))
    return next(
        slug
        for slug in itertools.chain([base], (f"{base}-{number}" for number in itertools.count(2)))
        if slug not in taken
    )


def renew_credentials(db, vault):
    """After a secret key change, encrypt older credentials with the new key."""
    with db.startup_session() as session:
        upstreams = session.scalars(select(Upstream).where(Upstream.credential.is_not(None)))
        sealed = [
            *((row, "credential", credential_owner(row.id), row.slug) for row in upstreams),
            *(
                (row, "target", channel_owner(row.id), row.name)
                for row in session.scalars(select(AlertChannel))
            ),
            *(
                (row, "secret", client_owner(row.id), row.details.get("client_name") or "an app")
                for row in session.scalars(
                    select(OAuthClient).where(OAuthClient.secret.is_not(None))
                )
            ),
        ]
        for row, field, owner, label in sealed:
            if vault.is_current(getattr(row, field)):
                continue
            try:
                setattr(row, field, vault.seal(vault.open(getattr(row, field), owner), owner))
            except VaultError:
                # The connection reports this itself and asks for the credential again.
                logger.warning("The saved secret of %s needs to be entered again", label)


class BoundaryMiddleware:
    def __init__(self, app, db, settings, limiter):
        self.app, self.db, self.settings, self.limiter = app, db, settings, limiter

    def admit(self, bearer):
        principal = authenticate(self.db, self.settings, bearer=bearer)
        self.limiter.check("mcp:" + principal.id, 120)
        return principal

    def record_rejected_call(self, bearer, body, reason):
        if body.get("method") != "tools/call":
            return
        with self.db.session() as session:
            key = find_key(session, bearer)
            user = session.get(User, key.user_id) if key else None
            if user:
                session.add(
                    Audit(
                        user_id=user.id,
                        user_name=user.name,
                        user_email=user.email,
                        client=key.name,
                        server_name="Gateway",
                        tool_name=str(body.get("params", {}).get("name", "unknown"))[:150],
                        request_id=str(body.get("id", uid()))[:100],
                        outcome="denied",
                        error=reason,
                    )
                )

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request = StarletteRequest(scope, receive)
        origin = request.headers.get("origin")
        if (
            origin
            and origin.rstrip("/") != self.settings.public_url
            and not scope["path"].startswith(OPEN_TO_OTHER_SITES)
        ):
            return await JSONResponse(
                {
                    "detail": f"Open Reeve at {self.settings.public_url}. This address does not "
                    "match REEVE_PUBLIC_URL, so the request was refused."
                },
                403,
            )(scope, receive, send)
        content_length = request.headers.get("content-length", "0")
        try:
            if int(content_length) > 256 * 1024:
                return await JSONResponse({"detail": "Request is too large"}, 413)(
                    scope, receive, send
                )
        except ValueError:
            return await JSONResponse({"detail": "Invalid Content-Length"}, 400)(
                scope, receive, send
            )
        if scope["method"] in {"POST", "PUT", "PATCH", "DELETE"}:
            # Check actual bytes before parsing, including chunked bodies without Content-Length.
            body = bytearray()
            original_receive = receive
            try:
                async with asyncio.timeout(15):
                    while True:
                        message = await original_receive()
                        if message["type"] == "http.disconnect":
                            return
                        body.extend(message.get("body", b""))
                        if len(body) > 256 * 1024:
                            return await JSONResponse({"detail": "Request is too large"}, 413)(
                                scope, original_receive, send
                            )
                        if not message.get("more_body", False):
                            break
            except TimeoutError:
                return await JSONResponse({"detail": "Request body timed out"}, 408)(
                    scope, original_receive, send
                )
            delivered = False

            async def receive():
                nonlocal delivered
                if not delivered:
                    delivered = True
                    return {"type": "http.request", "body": bytes(body), "more_body": False}
                return await original_receive()

            request = StarletteRequest(scope, receive)
        if scope["path"].rstrip("/") == "/mcp":
            authorization = request.headers.get("authorization", "")
            bearer = authorization[7:] if authorization.lower().startswith("bearer ") else None
            try:
                # A slow database connect must not stop the event loop, including
                # health probes and requests which already have database capacity.
                principal = await run_in_threadpool(self.admit, bearer)
                scope["reeve.principal"] = principal
            except HTTPException as exc:
                # Revoked and expired keys can still be attributed, but never authorize a call.
                if bearer and not bearer.startswith("chat.") and request.method == "POST":
                    try:
                        body = await request.json()
                        await run_in_threadpool(self.record_rejected_call, bearer, body, exc.detail)
                    except Exception:
                        logger.warning("Unable to record rejected MCP request")
                headers = dict(exc.headers or {})
                if exc.status_code == 401 and self.settings.offers_app_sign_in:
                    headers["WWW-Authenticate"] = challenge(self.settings, bool(bearer))
                return await JSONResponse(
                    {"detail": exc.detail}, exc.status_code, headers=headers
                )(scope, receive, send)
            except SQLAlchemyError:
                logger.warning("Database unavailable during MCP authentication")
                return await JSONResponse(
                    {"detail": "Database is temporarily unavailable. Please retry shortly."},
                    503,
                    headers={"Retry-After": "1"},
                )(scope, receive, send)

        async def secure_send(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.extend(
                    [(b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"no-referrer")]
                )
                if not any(name.lower() == b"cache-control" for name, _ in headers):
                    headers.append((b"cache-control", b"no-store"))
                if self.settings.secure:
                    headers.append((b"strict-transport-security", b"max-age=31536000"))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, secure_send)


def create_app(settings: Settings | None = None):
    settings = settings or Settings()
    db = Database(settings.database_url)
    ensure_secret_key(settings)
    vault = Vault(settings.secret_key, settings.retired_secret_keys)
    gateway = Gateway(db, settings, vault)
    alerts = Alerts(db, settings, vault, gateway.http_client)
    gateway.approvals = Approvals(db, settings, alerts.queue)
    agent = ChatAgent(settings, db, gateway)
    limiter = RateLimiter(db)

    @asynccontextmanager
    async def lifespan(application):
        check_secret_key(settings)
        # Off the event loop, so a stop signal still works while waiting.
        await run_in_threadpool(db.wait_until_ready)
        await run_in_threadpool(db.migrate, settings.testing)
        renew_credentials(db, vault)
        with db.startup_session() as session:
            existing_installation = session.scalar(select(User).limit(1)) is not None
            if settings.admin_email and not existing_installation:
                if len(settings.admin_password) < 12:
                    raise RuntimeError("REEVE_ADMIN_PASSWORD must be at least 12 characters")
                session.add(
                    User(
                        email=settings.admin_email.strip().lower(),
                        name=settings.admin_name,
                        role="admin",
                        password_hash=hash_password(settings.admin_password),
                    )
                )
            if not session.get(BootstrapState, "defaults"):
                # Defaults are installation seeds. Deleting a registry entry must
                # survive restarts, including an intentionally empty registry.
                if not existing_installation:
                    for server in json.loads(settings.initial_connections):
                        if session.scalar(select(Upstream).where(Upstream.slug == server["slug"])):
                            continue
                        validate_url(server["url"], settings.internal_hosts)
                        server_id, kind = uid(), server.get("kind", "mcp")
                        if kind == "mcp":
                            credential = server.get("credential")
                            auth_type = "bearer" if credential else "none"
                            readable = server.get("read_tools", [])
                        else:
                            credential = store_credential(
                                server["consumer_key"], server["consumer_secret"]
                            )
                            auth_type = "api_key"
                            readable = PLATFORMS[kind].tools.team_reads()
                        session.add(
                            Upstream(
                                id=server_id,
                                name=server["name"],
                                slug=server["slug"],
                                kind=kind,
                                url=server["url"],
                                auth_type=auth_type,
                                credential=vault.seal(credential, credential_owner(server_id))
                                if credential
                                else None,
                                permissions={name: "read" for name in readable},
                            )
                        )
                session.add(BootstrapState(name="defaults"))
        with db.session() as session:
            if setup_required(session):
                console.info(
                    "Reeve has no administrator yet. Finish setup at %s/setup#%s",
                    settings.public_url,
                    setup_code(settings.secret_key),
                )
        async with gateway.server.session_manager.run():
            jobs = BackgroundJobs(db, gateway, settings, alerts=alerts)
            task = asyncio.create_task(jobs.run()) if not settings.testing else None
            try:
                yield
            finally:
                if task:
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task
                await gateway.schema_checks.close()
        db.engine.dispose()

    app = FastAPI(
        title="Reeve API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
    )
    app.state.db, app.state.gateway, app.state.settings = db, gateway, settings
    app.state.vault, app.state.agent, app.state.alerts = vault, agent, alerts
    app.add_middleware(BoundaryMiddleware, db=db, settings=settings, limiter=limiter)

    @app.exception_handler(IntegrityError)
    async def integrity_error(request, exc):
        return JSONResponse({"detail": "That record already exists or is no longer available"}, 409)

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request, exc):
        logger.warning("Database unavailable during API request")
        return JSONResponse(
            {"detail": "Database is temporarily unavailable. Please retry shortly."},
            503,
            headers={"Retry-After": "1"},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        error = exc.errors()[0]
        if error["type"] == "value_error":
            # Written for people by the validators in schemas.py.
            return JSONResponse({"detail": str(error["ctx"]["error"])}, 422)
        field = ".".join(str(part) for part in error["loc"] if part not in {"body", "query"})
        return JSONResponse({"detail": f"{field}: {error['msg']}" if field else error["msg"]}, 422)

    def current(request: Request) -> Principal:
        principal = authenticate(db, settings, cookie=request.cookies.get(COOKIE))
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            expected = csrf(settings.secret_key, principal.session_id)
            if not hmac.compare_digest(
                request.headers.get("x-csrf-token", "").encode(), expected.encode()
            ):
                raise HTTPException(403, "CSRF token is missing or invalid")
        return principal

    def admin(principal=Depends(current)):
        if principal.role != "admin":
            raise HTTPException(403, "Administrator access is required")
        return principal

    def require_server(session, server_id):
        server = session.get(Upstream, server_id)
        if not server:
            raise HTTPException(404, "Server not found")
        return server

    def lock_server(session, server_id, principal):
        """Serialize edits to one connection, including edits made by another process."""
        server = session.scalar(
            select(Upstream).where(Upstream.id == server_id).with_for_update()
        )
        # The row lock may have waited behind another administrator's change.
        admin(refresh_principal(db, principal))
        if not server:
            raise HTTPException(404, "Server not found")
        return server

    def validate_server(url, auth_type, header_name):
        try:
            validate_url(url, settings.internal_hosts)
            if auth_type == "header":
                validate_header(header_name)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    def seal_credential(server_id, credential):
        if "\r" in credential or "\n" in credential:
            raise HTTPException(422, "Credential must fit in one HTTP header")
        return vault.seal(credential, credential_owner(server_id))

    def start_session(session, user, request, response):
        # Account changes replace this browser's authority in the same transaction.
        # Other devices stay signed in, and a failed transaction preserves the old session.
        previous_token = request.cookies.get(COOKIE)
        if previous_token:
            previous = session.scalar(
                select(LoginSession).where(LoginSession.token_hash == digest(previous_token))
            )
            if previous and not previous.revoked_at:
                previous.revoked_at = now()
        token = random_token()
        login_session = LoginSession(
            token_hash=digest(token),
            user_id=user.id,
            expires_at=now() + timedelta(hours=settings.session_hours),
        )
        session.add(login_session)
        session.flush()
        response.set_cookie(
            COOKIE,
            token,
            httponly=True,
            samesite="lax",
            secure=settings.secure,
            max_age=settings.session_hours * 3600,
            path="/",
        )
        return {
            "user": public_user(user),
            "csrf_token": csrf(settings.secret_key, login_session.id),
        }

    @app.get("/health/live")
    async def live():
        return {"status": "ok"}

    @app.get("/health/ready")
    def ready():
        try:
            with db.session() as session:
                session.execute(text("SELECT 1"))
            return {"status": "ok"}
        except Exception:
            raise HTTPException(503, "Database is unavailable") from None

    @app.get("/api/health")
    def health():
        return {
            "status": "ok",
            "chat_configured": bool(settings.gemini_api_key),
            "store_url": settings.store_url,
            "gateway_url": settings.gateway_url,
            "app_sign_in": settings.offers_app_sign_in,
        }

    @app.get("/api/setup")
    def setup_status():
        with db.session() as session:
            return {"required": setup_required(session)}

    @app.post("/api/setup", status_code=201)
    def finish_setup(body: SetupBody, request: Request, response: Response):
        limiter.check("setup:" + (request.client.host if request.client else "unknown"), 10)
        with db.session() as session:
            if not setup_required(session):
                raise HTTPException(409, "Reeve already has an administrator. Sign in instead.")
            if not code_matches(settings.secret_key, body.code):
                raise HTTPException(403, "That setup code is not right. Copy it from the server log.")
            # A primary key conflict stops two people from finishing setup at once.
            session.add(BootstrapState(name="administrator"))
            session.flush()
            user = User(
                email=body.email,
                name=body.name,
                role="admin",
                password_hash=hash_password(body.password),
            )
            session.add(user)
            session.flush()
            return start_session(session, user, request, response)

    @app.post("/api/auth/login")
    def login(body: LoginBody, request: Request, response: Response):
        limiter.check("login:" + (request.client.host if request.client else "unknown"), 10)
        with db.session() as session:
            user = session.scalar(select(User).where(User.email == body.email))
            if not user or not user.active or not check_password(user.password_hash, body.password):
                raise HTTPException(401, "Invalid email or password")
            return start_session(session, user, request, response)

    @app.get("/api/auth/me")
    def me(principal=Depends(current)):
        with db.session() as session:
            user = session.get(User, principal.id)
            return {
                "user": public_user(user),
                "csrf_token": csrf(settings.secret_key, principal.session_id),
            }

    @app.post("/api/auth/password")
    def change_password(body: PasswordBody, principal=Depends(current)):
        limiter.check("password:" + principal.id, 5)
        with db.session() as session:
            user = session.get(User, principal.id)
            if not check_password(user.password_hash, body.current):
                raise HTTPException(403, "The current password is wrong")
            user.password_hash = hash_password(body.new)
            # Whoever else knew the old password is signed out. This browser stays.
            session.execute(
                update(LoginSession)
                .where(
                    LoginSession.user_id == user.id,
                    LoginSession.id != principal.session_id,
                    LoginSession.revoked_at.is_(None),
                )
                .values(revoked_at=now())
            )
        return {"status": "changed"}

    @app.post("/api/auth/logout")
    def logout(response: Response, principal=Depends(current)):
        with db.session() as session:
            session.get(LoginSession, principal.session_id).revoked_at = now()
        response.delete_cookie(COOKIE, path="/")
        return {"status": "signed_out"}

    @app.get("/api/invites/{token}")
    def invite_preview(token: str, request: Request):
        limiter.check("invite:" + (request.client.host if request.client else "unknown"), 30)
        with db.session() as session:
            invite = session.scalar(select(Invite).where(Invite.token_hash == digest(token)))
            if not invite or invite.accepted_at or invite.expires_at <= now():
                raise HTTPException(404, "Invitation is invalid, expired, or already used")
            return {
                "email": invite.email,
                "role": invite.role,
                "expires_at": iso(invite.expires_at),
            }

    @app.post("/api/auth/accept-invite")
    def accept_invite(body: AcceptInvite, request: Request, response: Response):
        limiter.check("accept:" + (request.client.host if request.client else "unknown"), 10)
        with db.session() as session:
            invite = session.scalar(
                select(Invite).where(Invite.token_hash == digest(body.token)).with_for_update()
            )
            if not invite or invite.accepted_at or invite.expires_at <= now():
                raise HTTPException(404, "Invitation is invalid, expired, or already used")
            user = User(
                email=invite.email,
                name=body.name.strip(),
                role=invite.role,
                password_hash=hash_password(body.password),
            )
            session.add(user)
            invite.accepted_at = now()
            session.flush()
            return start_session(session, user, request, response)

    @app.get("/api/members")
    def members(principal=Depends(admin)):
        with db.session() as session:
            return [
                public_user(user)
                for user in session.scalars(select(User).order_by(User.created_at))
            ]

    @app.patch("/api/members/{user_id}")
    def edit_member(user_id: str, body: MemberUpdate, principal=Depends(admin)):
        with db.session() as session:
            # Serializing administrator edits also prevents removing the last active administrator.
            admins = list(
                session.scalars(
                    select(User)
                    .where(User.role == "admin", User.active.is_(True))
                    .order_by(User.id)
                    .with_for_update()
                )
            )
            # This row lock may have waited behind another administrator's edit.
            # Recheck the caller after that edit, before changing any account.
            admin(refresh_principal(db, principal))
            user = session.get(User, user_id)
            if not user:
                raise HTTPException(404, "Member not found")
            if (
                user.role == "admin"
                and user.active
                and len(admins) == 1
                and (body.role == "member" or body.active is False)
            ):
                raise HTTPException(409, "Keep at least one active administrator")
            if body.role is not None:
                user.role = body.role
            if body.active is not None:
                user.active = body.active
            return public_user(user)

    @app.get("/api/invites")
    def invites(principal=Depends(admin)):
        with db.session() as session:
            return [
                {
                    field: iso(getattr(invite, field))
                    for field in ("id", "email", "role", "expires_at", "accepted_at")
                }
                for invite in session.scalars(select(Invite).order_by(Invite.expires_at.desc()))
            ]

    @app.post("/api/invites", status_code=201)
    def create_invite(body: NewInvite, principal=Depends(admin)):
        token = random_token()
        with db.session() as session:
            if session.scalar(select(User).where(User.email == body.email)):
                raise HTTPException(409, "A member with that email already exists")
            invite = Invite(
                email=body.email,
                role=body.role,
                token_hash=digest(token),
                expires_at=now() + timedelta(days=2),
            )
            session.add(invite)
            session.flush()
            return {
                "id": invite.id,
                "email": invite.email,
                "role": invite.role,
                "expires_at": iso(invite.expires_at),
                "accepted_at": None,
                "invite_url": f"{settings.public_url}/invite/{token}",
            }

    @app.get("/api/keys")
    def keys(principal=Depends(current)):
        with db.session() as session:
            statement = select(ApiKey).order_by(ApiKey.created_at.desc())
            if principal.role != "admin":
                statement = statement.where(ApiKey.user_id == principal.id)
            return [public_key(key) for key in session.scalars(statement)]

    @app.post("/api/keys", status_code=201)
    def create_key(body: NewKey, principal=Depends(current)):
        user_id = body.user_id or principal.id
        if user_id != principal.id and principal.role != "admin":
            raise HTTPException(403, "You can only create your own keys")
        with db.session() as session:
            user = session.get(User, user_id)
            if not user or not user.active:
                raise HTTPException(404, "Active member not found")
            token = "reeve_" + random_token()
            key = ApiKey(
                user_id=user_id,
                name=body.name.strip(),
                prefix=token[:12],
                token_hash=digest(token),
                read_only=body.read_only,
                expires_at=now() + timedelta(days=body.expires_in_days)
                if body.expires_in_days
                else None,
            )
            session.add(key)
            session.flush()
            return {"key": token, "record": public_key(key)}

    @app.delete("/api/keys/{key_id}")
    def revoke_key(key_id: str, principal=Depends(current)):
        with db.session() as session:
            key = session.get(ApiKey, key_id)
            if not key or (key.user_id != principal.id and principal.role != "admin"):
                raise HTTPException(404, "Key not found")
            if not key.revoked_at:
                key.revoked_at = now()
            return public_key(key)

    @app.get("/api/servers")
    def servers(principal=Depends(current)):
        with db.session() as session:
            return [
                public_server(server)
                for server in session.scalars(select(Upstream).order_by(Upstream.slug))
            ]

    @app.post("/api/servers", status_code=201)
    async def add_server(body: ServerBody, principal=Depends(admin)):
        validate_server(body.url, body.auth_type, body.header_name)
        if body.auth_type != "none" and not body.credential:
            raise HTTPException(422, "A credential is required for authenticated servers")
        server_id = uid()
        with db.session() as session:
            session.add(
                Upstream(
                    id=server_id,
                    name=body.name,
                    slug=body.slug,
                    url=body.url,
                    auth_type=body.auth_type,
                    header_name=body.header_name,
                    credential=seal_credential(server_id, body.credential)
                    if body.credential
                    else None,
                    enabled=body.enabled,
                )
            )
        await gateway.refresh(server_id)
        with db.session() as session:
            return public_server(require_server(session, server_id))

    @app.patch("/api/servers/{server_id}")
    async def edit_server(server_id: str, body: ServerUpdate, principal=Depends(admin)):
        values = body.model_dump(exclude_unset=True)
        with db.session() as session:
            server = lock_server(session, server_id, principal)
            if server.kind != "mcp" and not values.keys() <= {"name", "enabled"}:
                raise HTTPException(422, "Change a store's address or keys through /api/stores")
            url = values.get("url") or server.url
            validate_server(
                url,
                values.get("auth_type") or server.auth_type,
                values.get("header_name", server.header_name),
            )
            if url != server.url:
                # An endpoint change is a new trust decision. Do not inherit read permissions.
                server.tools, server.permissions = [], {}
            for field in ("name", "url", "auth_type", "header_name", "enabled"):
                if field in values and (values[field] is not None or field == "header_name"):
                    setattr(server, field, values[field])
            if body.clear_credential:
                server.credential = None
            elif body.credential:
                server.credential = seal_credential(server_id, body.credential)
            server.revision += 1
            if not server.enabled:
                server.status, server.last_error = "Disabled", None
        await gateway.refresh(server_id)
        with db.session() as session:
            return public_server(require_server(session, server_id))

    async def try_store(platform, url, key, secret):
        try:
            return await gateway.check_store(platform, url, {"key": key, "secret": secret})
        except StoreError as exc:
            raise HTTPException(422, f"{exc} {exc.detail}".strip()) from None

    @app.post("/api/stores", status_code=201)
    async def add_store(body: StoreBody, principal=Depends(admin)):
        # Nothing is saved until the store has accepted the keys.
        details = await try_store(
            body.platform, body.url, body.consumer_key, body.consumer_secret
        )
        platform, server_id = PLATFORMS[body.platform], uid()
        with db.session() as session:
            # Connecting took a while. The administrator may have lost access meanwhile.
            admin(refresh_principal(db, principal))
            name = body.name or details.name or platform.label
            server = Upstream(
                id=server_id,
                name=name,
                slug=body.slug or free_slug(session, name),
                kind=body.platform,
                url=body.url,
                auth_type="api_key",
                credential=vault.seal(
                    store_credential(body.consumer_key, body.consumer_secret),
                    credential_owner(server_id),
                ),
                status="Connected",
                last_checked_at=now(),
                details=details.save(),
                tools=platform.tools.catalog(),
                permissions=dict.fromkeys(platform.tools.team_reads(), "read")
                if body.team_can_read
                else {},
            )
            session.add(server)
            session.flush()
            return public_server(server)

    @app.patch("/api/stores/{server_id}")
    async def edit_store(server_id: str, body: StoreUpdate, principal=Depends(admin)):
        with db.session() as session:
            server = require_server(session, server_id)
            if server.kind == "mcp":
                raise HTTPException(404, "Store not found")
            kind, url, revision = server.kind, body.url or server.url, server.revision
            moved = url != server.url
            if moved and not body.consumer_key:
                raise HTTPException(422, "Enter the keys of the store at the new address")
        details = None
        if body.consumer_key:
            details = await try_store(kind, url, body.consumer_key, body.consumer_secret)
        with db.session() as session:
            server = lock_server(session, server_id, principal)
            if server.revision != revision:
                raise HTTPException(409, "Someone else changed this store. Review it and try again.")
            if body.name:
                server.name = body.name
            if body.enabled is not None:
                server.enabled = body.enabled
            if details:
                server.url, server.details = url, details.save()
                server.credential = vault.seal(
                    store_credential(body.consumer_key, body.consumer_secret),
                    credential_owner(server_id),
                )
            if moved:
                # Another address is another store. Who may use it is a new decision.
                server.permissions = {}
            server.revision += 1
        await gateway.refresh(server_id)
        with db.session() as session:
            return public_server(require_server(session, server_id))

    @app.delete("/api/servers/{server_id}")
    async def remove_server(server_id: str, principal=Depends(admin)):
        with db.session() as session:
            session.delete(lock_server(session, server_id, principal))
        return {"status": "removed"}

    @app.post("/api/servers/{server_id}/refresh")
    async def refresh_server(server_id: str, principal=Depends(admin)):
        with db.session() as session:
            require_server(session, server_id)
        await gateway.refresh(server_id)
        with db.session() as session:
            return public_server(require_server(session, server_id))

    @app.patch("/api/servers/{server_id}/tools/permissions")
    async def tool_permissions(server_id: str, body: PermissionUpdate, principal=Depends(admin)):
        with db.session() as session:
            server = lock_server(session, server_id, principal)
            names = {tool["name"] for tool in server.tools}
            if not set(body.permissions).issubset(names):
                raise HTTPException(422, "Permissions can only name tools in the current catalog")
            server.permissions = {**server.permissions, **body.permissions}
            return public_server(server)

    @app.get("/api/overview")
    def workspace_overview(
        days: int = Query(7, ge=7, le=90),
        zone: str = Query("UTC", max_length=64),
        principal=Depends(current),
    ):
        return overview(db, principal, days, zone)

    @app.get("/api/audit/summary")
    def activity_summary(
        window: AuditWindow = "24h",
        server_id: str | None = Query(None, max_length=36),
        user_id: str | None = Query(None, max_length=36),
        principal=Depends(current),
    ):
        try:
            return audit_summary(db, principal, window, now(), server_id, user_id)
        except SQLAlchemyError:
            logger.warning("Unable to load activity summary")
            raise HTTPException(
                503, "Activity summary is temporarily unavailable", headers={"Retry-After": "1"}
            ) from None

    @app.get("/api/audit")
    def audit(
        limit: int = Query(50, ge=1, le=200),
        offset: int = Query(0, ge=0),
        outcome: str | None = None,
        changes: bool | None = None,
        server_id: str | None = None,
        user_id: str | None = None,
        principal=Depends(current),
    ):
        conditions = [] if changes is None else [Audit.changes.is_(changes)]
        if principal.role != "admin":
            conditions.append(Audit.user_id == principal.id)
        elif user_id:
            conditions.append(Audit.user_id == user_id)
        if outcome:
            conditions.append(Audit.outcome == outcome)
        if server_id:
            conditions.append(Audit.server_id == server_id)
        with db.session() as session:
            total = session.scalar(select(func.count()).select_from(Audit).where(*conditions))
            rows = session.scalars(
                select(Audit)
                .where(*conditions)
                .order_by(Audit.timestamp.desc(), Audit.id.desc())
                .limit(limit)
                .offset(offset)
            )
            return {
                "total": total,
                "items": [
                    {
                        column.name: iso(getattr(row, column.name))
                        for column in Audit.__table__.columns
                    }
                    for row in rows
                ],
            }

    @app.post("/api/chat")
    async def chat(body: ChatBody, principal=Depends(current)):
        await run_in_threadpool(limiter.check, "chat:" + principal.id, 12)
        return await agent.run(principal, body.messages)

    @app.post("/api/chat/confirm")
    async def confirm(body: ConfirmBody, principal=Depends(current)):
        return await agent.confirm(principal, body.id, body.approve, body.version)

    if settings.offers_app_sign_in:
        app_sign_in = AppSignIn(db, settings, vault, gateway.http_client)
        app.state.app_sign_in = app_sign_in
        app.router.routes.extend(protocol_routes(app_sign_in, limiter))
        app.include_router(console_routes(app_sign_in, current))
    app.include_router(approval_routes(db, settings, vault, gateway, alerts, current, admin))

    # REST routes are matched first. Everything else is the MCP endpoint or the console.
    app.mount("/", Frontend(gateway.mcp_app, find_console(settings.console_dir)))
    return app


app = create_app()
