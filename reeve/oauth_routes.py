"""The addresses AI clients use to sign people in, and the console's side of it."""

import base64
import binascii
from types import SimpleNamespace
from urllib.parse import unquote, urlencode

from fastapi import APIRouter, Depends, HTTPException
from mcp.server.auth.handlers.authorize import AuthorizationHandler
from mcp.server.auth.handlers.metadata import MetadataHandler, ProtectedResourceMetadataHandler
from mcp.server.auth.handlers.register import RegistrationHandler
from mcp.server.auth.handlers.revoke import RevocationHandler
from mcp.server.auth.handlers.token import TokenHandler
from mcp.server.auth.middleware.client_auth import ClientAuthenticator
from mcp.server.auth.provider import construct_redirect_uri
from mcp.server.auth.settings import ClientRegistrationOptions
from mcp.shared.auth import OAuthMetadata, ProtectedResourceMetadata
from starlette.concurrency import run_in_threadpool
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse
from starlette.routing import Route, request_response

from reeve.oauth import AppSignIn
from reeve.schemas import Model

RESOURCE_METADATA = "/.well-known/oauth-protected-resource"
SERVER_METADATA = "/.well-known/oauth-authorization-server"
# Clients that run in a browser call these from their own address. None of them uses a
# cookie, so another site gains nothing by calling them.
OPEN_TO_OTHER_SITES = (
    RESOURCE_METADATA,
    SERVER_METADATA,
    "/oauth/token",
    "/oauth/register",
    "/oauth/revoke",
)


def challenge(settings, presented: bool) -> str:
    """Tell a client that got 401 where it can sign the person in."""
    parts = [f'resource_metadata="{settings.public_url}{RESOURCE_METADATA}/mcp"']
    if presented:
        parts.insert(0, 'error="invalid_token"')
    return "Bearer " + ", ".join(parts)


async def complete(request: Request) -> Request:
    """Fill in what the library insists on but the standards leave to the client."""
    form = {name: text for name, text in (await request.form()).items() if isinstance(text, str)}
    if "client_id" not in form:
        # With HTTP Basic the client may name itself in the header alone.
        kind, _, value = request.headers.get("authorization", "").partition(" ")
        try:
            decoded = base64.b64decode(value).decode() if kind.lower() == "basic" else ""
        except (binascii.Error, UnicodeDecodeError):
            decoded = ""
        if ":" in decoded:
            form["client_id"] = unquote(decoded.split(":", 1)[0])
    # Reeve has no scopes. A client may still repeat the ones it asked for.
    form.pop("scope", None)
    # Public clients have no secret, and disconnecting fails when the field is missing.
    form.setdefault("client_secret", "")
    body = urlencode(form).encode()

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    return Request(request.scope, receive)


def protocol_routes(app_sign_in: AppSignIn, limiter) -> list[Route]:
    settings, address = app_sign_in.settings, app_sign_in.issuer
    methods = ["none", "client_secret_post", "client_secret_basic"]
    server = OAuthMetadata(
        issuer=address,
        authorization_endpoint=f"{address}/oauth/authorize",
        token_endpoint=f"{address}/oauth/token",
        registration_endpoint=f"{address}/oauth/register",
        revocation_endpoint=f"{address}/oauth/revoke",
        grant_types_supported=["authorization_code", "refresh_token"],
        token_endpoint_auth_methods_supported=methods,
        revocation_endpoint_auth_methods_supported=methods,
        code_challenge_methods_supported=["S256"],
        client_id_metadata_document_supported=True,
        authorization_response_iss_parameter_supported=True,
    )
    resource = ProtectedResourceMetadata(
        resource=settings.gateway_url, authorization_servers=[address], resource_name="Reeve"
    )
    authenticator = ClientAuthenticator(SimpleNamespace(get_client=app_sign_in.returning_client))
    exchange = TokenHandler(app_sign_in, authenticator)
    disconnecting = RevocationHandler(app_sign_in, authenticator)
    authorization = AuthorizationHandler(app_sign_in)

    async def authorize(request):
        response = await authorization.handle(request)
        target = response.headers.get("location")
        if not target:
            # The library answers in JSON when it has no safe address to return to.
            return RedirectResponse(f"{address}/connect/invalid", 302)
        if not target.startswith(f"{address}/connect/"):
            # Clients ignore an answer, even a refusal, that does not say who sent it.
            response.headers["location"] = construct_redirect_uri(target, iss=address)
        return response

    async def token(request):
        return await exchange.handle(await complete(request))

    async def revoke(request):
        return await disconnecting.handle(await complete(request))

    def route(path, handler, methods, name, limit=None):
        async def limited(request):
            if limit:
                caller = request.client.host if request.client else "unknown"
                try:
                    await run_in_threadpool(limiter.check, f"{name}:{caller}", limit)
                except HTTPException as exc:
                    return JSONResponse(
                        {"error": "temporarily_unavailable", "error_description": exc.detail},
                        429,
                        headers=exc.headers,
                    )
            return await handler(request)

        if not path.startswith(OPEN_TO_OTHER_SITES):
            return Route(path, endpoint=limited, methods=methods)
        endpoint = CORSMiddleware(
            request_response(limited),
            allow_origins="*",
            allow_methods=methods,
            allow_headers=["*"],
        )
        return Route(path, endpoint=endpoint, methods=[*methods, "OPTIONS"])

    registration = RegistrationHandler(app_sign_in, ClientRegistrationOptions(enabled=True))
    describe_resource = ProtectedResourceMetadataHandler(resource).handle
    return [
        route(f"{RESOURCE_METADATA}/mcp", describe_resource, ["GET"], "metadata"),
        route(RESOURCE_METADATA, describe_resource, ["GET"], "metadata"),
        route(SERVER_METADATA, MetadataHandler(server).handle, ["GET"], "metadata"),
        route("/oauth/authorize", authorize, ["GET"], "authorize", 30),
        route("/oauth/token", token, ["POST"], "token", 60),
        route("/oauth/register", registration.handle, ["POST"], "register", 10),
        route("/oauth/revoke", revoke, ["POST"], "disconnect", 60),
    ]


class ConnectBody(Model):
    approve: bool
    read_only: bool = False


def console_routes(app_sign_in: AppSignIn, current) -> APIRouter:
    router = APIRouter(prefix="/api/connect")

    @router.get("/{request_id}")
    def describe(request_id: str, principal=Depends(current)):
        return app_sign_in.describe(request_id)

    @router.post("/{request_id}")
    def decide(request_id: str, body: ConnectBody, principal=Depends(current)):
        return {
            "redirect_url": app_sign_in.decide(request_id, principal, body.approve, body.read_only)
        }

    return router
