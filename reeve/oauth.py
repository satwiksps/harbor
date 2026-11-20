"""Let AI clients connect by signing a person in, as the MCP specification describes.

The MCP library speaks the protocol. This module decides who a client is, asks the person
in the console, and keeps what was agreed. An app someone connects becomes a key in the
same table as personal keys, so permissions, rules, approvals, Activity and revoking all
work the same for both.
"""

import re
from urllib.parse import urlsplit

from mcp.shared.auth import OAuthClientInformationFull
from pydantic import AnyUrl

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
