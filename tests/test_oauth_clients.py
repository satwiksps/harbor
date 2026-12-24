"""Who an AI client is, and where it may send people back."""

import asyncio

import httpx2
import pytest

from reeve.config import Settings
from reeve.oauth import AppSignIn, check_redirect, client_from, same_except_port

CALLBACK = "http://127.0.0.1:43110/callback"
CLAUDE = {
    "client_id": "https://claude.ai/oauth/mcp-oauth-client-metadata",
    "client_name": "Claude",
    "redirect_uris": ["https://claude.ai/api/mcp/auth_callback"],
    "token_endpoint_auth_method": "none",
}


def answering(answer):
    """Sign-in whose outside requests end here, and the addresses it asked for."""
    reads = []

    def respond(request):
        reads.append(str(request.url))
        return answer(request)

    transport = httpx2.MockTransport(respond)
    settings = Settings(public_url="http://localhost:8080")
    return AppSignIn(None, settings, None, lambda: httpx2.AsyncClient(transport=transport)), reads


def test_redirects_may_open_apps_but_never_run_code():
    for fine in (
        "https://claude.ai/callback",
        "http://localhost:3000/callback",
        "http://[::1]:3000/callback",
        "cursor://anysphere.cursor/oauth/callback",
        "com.example.app:/callback",
    ):
        assert check_redirect(fine) == fine
    for bad in (
        "http://example.com/callback",
        "javascript:alert(1)",
        "javascript://%0aalert(1)",
        "JavaScript:/alert(1)",
        "data:text/html,x",
        "file:///etc/passwd",
        "https://user@example.com/",
        "https://example.com/#x",
        "https:///nohost",
        "mailto:x@example.com",
        "",
    ):
        with pytest.raises(ValueError):
            check_redirect(bad)


def test_only_the_port_may_differ_on_this_computer():
    assert same_except_port("http://localhost/callback", "http://localhost:5000/callback")
    for registered, asked in (
        ("http://localhost/callback", "http://127.0.0.1:5000/callback"),
        ("http://localhost/callback", "http://localhost:5000/other"),
        ("http://localhost/callback", "http://localhost:5000/callback?next=x"),
        ("https://claude.ai/callback", "https://claude.ai:8443/callback"),
        ("http://localhost/callback", "https://localhost:5000/callback"),
    ):
        assert not same_except_port(registered, asked)


def test_names_cannot_mislead_or_fill_the_screen():
    def shown(name):
        details = {"client_name": name, "redirect_uris": [CALLBACK]}
        return client_from(details, client_id="1").client_name

    assert shown("Claude\n\n" + "x" * 500) == "Claude " + "x" * 93
    assert shown("Cl\u200baude\u202e gnp.exe") == "Claude gnp.exe"
    assert shown("\u202e") == shown(None) == "Unnamed app"
    assert shown("\u7d05\u8336 Caf\u00e9") == "\u7d05\u8336 Caf\u00e9"


@pytest.mark.parametrize(
    "document",
    [
        {**CLAUDE, "client_id": "https://claude.ai/other"},
        {**CLAUDE, "redirect_uris": []},
        {**CLAUDE, "redirect_uris": ["javascript:alert(1)"]},
        {**CLAUDE, "redirect_uris": "https://claude.ai/callback"},
        {**CLAUDE, "token_endpoint_auth_method": "private_key_jwt"},
        {
            **CLAUDE,
            "token_endpoint_auth_method": ["none"],
            "token_endpoint_auth_methods_supported": 5,
        },
        ["not", "an", "object"],
        "x" * 20_000,
    ],
)
async def test_unusable_descriptions_are_refused(document):
    sign_in, _ = answering(lambda _: httpx2.Response(200, json=document))
    assert await sign_in.get_client(CLAUDE["client_id"]) is None


@pytest.mark.parametrize(
    "address",
    [
        "https://claude.ai",
        "https://claude.ai/",
        "https://claude.ai/a/../b",
        "https://user:pass@claude.ai/client.json",
        "https://claude.ai/client.json#part",
        "https://localhost/client.json",
        "https://169.254.169.254/latest/meta-data",
        "https://10.0.0.5/client.json",
        "https://cl\u0430ude.ai/oauth/mcp-oauth-client-metadata",
    ],
)
async def test_client_addresses_cannot_reach_into_the_network(address):
    sign_in, reads = answering(lambda _: httpx2.Response(200, json=CLAUDE))
    assert await sign_in.get_client(address) is None
    assert reads == []


async def test_descriptions_are_kept_as_long_as_their_site_allows(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr("reeve.oauth.time.monotonic", lambda: clock[0])
    sign_in, reads = answering(
        lambda _: httpx2.Response(200, json=CLAUDE, headers={"Cache-Control": "max-age=600"})
    )
    for seconds, expected in ((0, 1), (590, 1), (20, 2)):
        clock[0] += seconds
        assert (await sign_in.get_client(CLAUDE["client_id"])).verified_host == "claude.ai"
        assert len(reads) == expected


async def test_slow_or_broken_sites_do_not_hold_anyone_up(monkeypatch):
    monkeypatch.setattr("reeve.oauth.DOCUMENT_SECONDS", 0.05)

    async def never(request):
        await asyncio.sleep(5)

    def broken(request):
        raise httpx2.ConnectError("refused")

    for answer in (never, broken, lambda _: httpx2.Response(500)):
        transport = httpx2.MockTransport(answer)
        sign_in = AppSignIn(
            None, Settings(), None, lambda t=transport: httpx2.AsyncClient(transport=t)
        )
        assert await sign_in.get_client(CLAUDE["client_id"]) is None
