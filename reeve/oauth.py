"""Let AI clients connect by signing a person in, as the MCP specification describes.

The MCP library speaks the protocol. This module decides who a client is, asks the person
in the console, and keeps what was agreed. An app someone connects becomes a key in the
same table as personal keys, so permissions, rules, approvals, Activity and revoking all
work the same for both.
"""

import asyncio
import json
import re
import time
from datetime import timedelta
from urllib.parse import urlsplit

import httpcore2
import httpx2
from fastapi import HTTPException
from mcp.server.auth.provider import (
    AuthorizationParams,
    AuthorizeError,
    RegistrationError,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull
from pydantic import AnyUrl
from sqlalchemy import update
from starlette.concurrency import run_in_threadpool

from reeve.models import OAuthClient, SignInRequest, now
from reeve.network import validate_url
from reeve.security import digest, random_token
from reeve.vault import VaultError

ENDED = "This request has ended. Start again from your AI client."
REQUEST_LIFETIME = timedelta(minutes=10)
CODE_LIFETIME = timedelta(minutes=1)
DOCUMENT_BYTES, DOCUMENT_SECONDS = 16 * 1024, 5
CACHED_DOCUMENTS = 200
# Anyone may register, so each registration has to stay small.
REGISTRATION_BYTES = 4 * 1024
LOOPBACK = {"localhost", "127.0.0.1", "[::1]", "::1"}
# Addresses that would run code or read files in the browser instead of opening an app.
UNSAFE_SCHEMES = {
    "about",
    "blob",
    "data",
    "file",
    "intent",
    "javascript",
    "vbscript",
    "view-source",
}


def client_owner(client_id: str) -> str:
    return f"app:{client_id}"


def check_redirect(uri: str) -> str:
    """Accept HTTPS, this computer, and addresses that open an installed app."""
    parts = urlsplit(uri)
    scheme = parts.scheme.lower()
    safe = (
        scheme == "https"
        and parts.hostname
        or scheme == "http"
        and parts.hostname in LOOPBACK
        or scheme not in {"http", "https", *UNSAFE_SCHEMES}
        and re.fullmatch(r"[a-z][a-z0-9+.-]{1,60}", scheme)
        and uri[len(scheme) :].startswith(":/")
    )
    if not safe or parts.fragment or parts.username or parts.password or len(uri) > 2048:
        raise ValueError("Redirect addresses must use https, this computer or an app's own scheme")
    return uri


def same_except_port(registered: str, asked: str) -> bool:
    """Programs on this computer use whichever port is free, so only the port may differ."""
    a, b = urlsplit(registered), urlsplit(asked)
    return (
        a.scheme == b.scheme == "http"
        and a.hostname == b.hostname
        and a.hostname in LOOPBACK
        and (a.path or "/", a.query) == (b.path or "/", b.query)
    )


class Client(OAuthClientInformationFull):
    """What Reeve needs to know about an AI client."""

    # The host that served the client's own description. Nobody else can use its name.
    verified_host: str | None = None

    def validate_redirect_uri(self, redirect_uri: AnyUrl | None) -> AnyUrl:
        if redirect_uri is not None and any(
            same_except_port(str(registered), str(redirect_uri))
            for registered in self.redirect_uris or []
        ):
            return redirect_uri
        return super().validate_redirect_uri(redirect_uri)

    def validate_scope(self, requested_scope: str | None) -> list[str] | None:
        # Access follows the person's role, the rules and what they choose while connecting.
        return None


def client_from(details: dict, **values) -> Client:
    """Build a client from what it says about itself, keeping only what is used."""
    # Invisible and direction-changing characters could make one name look like another.
    name = " ".join(str(details.get("client_name") or "").split())
    name = "".join(character for character in name if character.isprintable())
    methods = details.get("token_endpoint_auth_methods_supported")
    methods = methods if isinstance(methods, list) else []
    method = details.get("token_endpoint_auth_method") or "none"
    redirects = details.get("redirect_uris")
    if not isinstance(redirects, list) or not 1 <= len(redirects) <= 20:
        raise ValueError("The client has to name between 1 and 20 redirect addresses")
    return Client(
        **{
            "client_name": name[:100] or "Unnamed app",
            "redirect_uris": [check_redirect(str(uri)) for uri in redirects],
            # Some clients prefer a method Reeve does not offer, but can do without one.
            "token_endpoint_auth_method": "none" if "none" in methods else method,
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            **values,
        }
    )


class AppSignIn:
    """Reeve as the authorization server for its own MCP endpoint."""

    def __init__(self, db, settings, vault, http_client):
        self.db, self.settings, self.vault = db, settings, vault
        self.http_client = http_client
        self.documents: dict[str, tuple[float, Client]] = {}

    @property
    def issuer(self) -> str:
        return self.settings.public_url

    # Clients

    async def get_client(self, client_id: str) -> Client | None:
        if client_id.startswith("https://"):
            return await self._described_client(client_id)
        return await run_in_threadpool(self._registered_client, client_id)

    async def returning_client(self, client_id: str) -> Client | None:
        """The client behind a code or token it already holds.

        A client that describes itself has no secret to check, and its code or token names
        it. Reading its description again would only sign people out whenever its site is down.
        """
        if client_id.startswith("https://"):
            return Client(
                client_id=client_id, redirect_uris=None, token_endpoint_auth_method="none"
            )
        return await run_in_threadpool(self._registered_client, client_id)

    def _registered_client(self, client_id: str) -> Client | None:
        with self.db.session() as session:
            row = session.get(OAuthClient, client_id[:36])
            if not row or row.id != client_id:
                return None
            try:
                secret = self.vault.open(row.secret, client_owner(row.id)) if row.secret else None
            except VaultError:
                # The secret key changed without the old one. The client registers again.
                return None
            return client_from(row.details, client_id=row.id, client_secret=secret)

    async def _described_client(self, address: str) -> Client | None:
        """Read the description a client publishes at the address it uses as its ID."""
        expires, client = self.documents.get(address, (0, None))
        if expires > time.monotonic():
            return client
        try:
            parts = validate_url(address, set())
            if parts.path in {"", "/"} or "/." in parts.path or len(address) > 2048:
                return None
            if not address.isascii():
                # Letters of other alphabets can imitate the host of a well-known client.
                return None
            async with asyncio.timeout(DOCUMENT_SECONDS), self.http_client() as http:
                response = await http.get(
                    address,
                    headers={"Accept": "application/json", "User-Agent": "Reeve"},
                )
            if response.status_code != 200 or len(response.content) > DOCUMENT_BYTES:
                return None
            details = json.loads(response.content)
            if not isinstance(details, dict) or details.get("client_id") != address:
                return None
            client = client_from(details, client_id=address, verified_host=parts.hostname)
            if client.token_endpoint_auth_method != "none":
                return None
        except (httpx2.HTTPError, httpcore2.NetworkError, httpcore2.TimeoutException):
            return None
        except (httpcore2.ProtocolError, TimeoutError, ValueError, RecursionError):
            return None
        age = re.search(r"max-age=(\d{1,9})", response.headers.get("cache-control", ""))
        keep = min(max(int(age.group(1)) if age else 300, 60), 3600)
        if len(self.documents) >= CACHED_DOCUMENTS:
            self.documents.clear()
        self.documents[address] = (time.monotonic() + keep, client)
        return client

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        """Remember a client that registered itself. Its name is only a claim."""
        details = client_info.model_dump(
            mode="json",
            include={"client_name", "redirect_uris", "token_endpoint_auth_method"},
        )
        if len(json.dumps(details)) > REGISTRATION_BYTES:
            raise RegistrationError("invalid_client_metadata", "The registration is too long")
        try:
            client_from(details, client_id=client_info.client_id)
        except ValueError:
            raise RegistrationError(
                "invalid_redirect_uri",
                "Redirect addresses must use https, this computer or an app's own scheme",
            ) from None
        secret = client_info.client_secret

        def save():
            with self.db.session() as session:
                session.add(
                    OAuthClient(
                        id=client_info.client_id,
                        details=details,
                        secret=self.vault.seal(secret, client_owner(client_info.client_id))
                        if secret
                        else None,
                    )
                )

        await run_in_threadpool(save)

    # Asking the person

    async def authorize(self, client: Client, params: AuthorizationParams) -> str:
        """Save the request and send the browser to the console, where the person decides."""
        wanted = (params.resource or self.settings.gateway_url).rstrip("/")
        if wanted.lower() not in {self.settings.gateway_url.lower(), self.issuer.lower()}:
            raise AuthorizeError("invalid_target", "This server only signs in to its own address")
        if len(params.state or "") > 4096 or not 43 <= len(params.code_challenge) <= 128:
            raise AuthorizeError("invalid_request", "The state or code challenge has a wrong size")
        request_id = random_token()

        def save():
            with self.db.session() as session:
                session.add(
                    SignInRequest(
                        id=request_id,
                        client_id=client.client_id,
                        client_name=client.client_name,
                        verified_host=client.verified_host,
                        redirect_uri=str(params.redirect_uri),
                        redirect_given=params.redirect_uri_provided_explicitly,
                        code_challenge=params.code_challenge,
                        state=params.state,
                        expires_at=now() + REQUEST_LIFETIME,
                    )
                )

        await run_in_threadpool(save)
        return f"{self.issuer}/connect/{request_id}"

    def _open_request(self, session, request_id: str) -> SignInRequest:
        request = session.get(SignInRequest, request_id)
        if not request or request.decided_at or request.expires_at <= now():
            raise HTTPException(404, ENDED)
        return request

    def describe(self, request_id: str) -> dict:
        """What the person needs to know before they agree."""
        with self.db.session() as session:
            request = self._open_request(session, request_id)
            target = urlsplit(request.redirect_uri)
            local = target.hostname in LOOPBACK
            return {
                "client_name": request.client_name,
                "verified_host": request.verified_host,
                "sends_to": "this computer"
                if local
                else target.hostname
                if target.scheme == "https"
                else f"an app on this device ({target.scheme})",
                "local": local or target.scheme != "https",
            }

    def decide(self, request_id: str, principal, approve: bool, read_only: bool) -> str:
        """Settle a request and return the address that takes the person back to the client."""
        with self.db.session() as session:
            request = self._open_request(session, request_id)
            # Whoever gets here first decides, also when two pages answer at once.
            claimed = session.execute(
                update(SignInRequest)
                .where(SignInRequest.id == request.id, SignInRequest.decided_at.is_(None))
                .values(decided_at=now(), user_id=principal.id)
            )
            if not claimed.rowcount:
                raise HTTPException(404, ENDED)
            answer = {"state": request.state, "iss": self.issuer}
            if not approve:
                return construct_redirect_uri(request.redirect_uri, error="access_denied", **answer)
            code = random_token()
            request.code_hash, request.read_only = digest(code), read_only
            request.expires_at = now() + CODE_LIFETIME
            return construct_redirect_uri(request.redirect_uri, code=code, **answer)
