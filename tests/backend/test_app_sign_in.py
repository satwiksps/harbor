"""Connecting AI clients by signing in, with the MCP library's own client on the other end."""

import asyncio
import base64
import hashlib
import json
import secrets
from datetime import timedelta
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx2
import pytest
from mcp import Client
from mcp.client.auth import OAuthClientProvider
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.auth import AuthorizationCodeResult, OAuthClientMetadata
from sqlalchemy import select

from reeve.app import create_app, renew_credentials
from reeve.config import Settings
from reeve.models import ApiKey, AppToken, Audit, OAuthClient, SignInRequest, now
from reeve.vault import Vault
from tests.backend.test_approvals import REFUND, refunds
from tests.backend.test_backend import allow_changes, seed_upstream
from tests.backend.test_catalog import connect_fake_upstream, create_product_is_refused
from tests.backend.test_stores import connect, replace_store, tool

HOME = "http://localhost:8080"
CALLBACK = "http://127.0.0.1:43110/callback"
# These are the documents real clients publish, shortened to what matters.
CLAUDE = {
    "client_id": "https://claude.ai/oauth/mcp-oauth-client-metadata",
    "client_name": "Claude",
    "redirect_uris": ["https://claude.ai/api/mcp/auth_callback"],
    "token_endpoint_auth_method": "none",
}
CLAUDE_CODE = {
    "client_id": "https://claude.ai/oauth/claude-code-client-metadata",
    "client_name": "Claude Code",
    "redirect_uris": ["http://localhost/callback", "http://127.0.0.1/callback"],
    "token_endpoint_auth_method": "none",
}
CHATGPT = {
    "client_id": "https://chatgpt.com/oauth/client.json",
    "client_name": "ChatGPT",
    "redirect_uris": ["https://chatgpt.com/connector_platform_oauth_redirect"],
    "token_endpoint_auth_method": "private_key_jwt",
    "token_endpoint_auth_methods_supported": ["none", "private_key_jwt"],
}
HttpClient = httpx2.AsyncClient


@pytest.fixture
async def reeve(tmp_path):
    password = secrets.token_urlsafe(24)
    app = create_app(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'reeve.db'}",
            testing=True,
            secret_key=secrets.token_urlsafe(48),
            admin_email="admin@example.test",
            admin_password=password,
            public_url=HOME,
            allowed_internal_hosts="woo",
        )
    )
    started, stopped = asyncio.Event(), asyncio.Event()

    async def lifespan():
        async with app.router.lifespan_context(app):
            started.set()
            await stopped.wait()

    task = asyncio.create_task(lifespan())
    await started.wait()
    async with HttpClient(transport=httpx2.ASGITransport(app=app), base_url=HOME) as http:
        signed_in = await http.post(
            "/api/auth/login", json={"email": "admin@example.test", "password": password}
        )
        http.headers["X-CSRF-Token"] = signed_in.json()["csrf_token"]
        yield app, http
    stopped.set()
    await task


def visitor(app):
    """A browser or program that is not signed in."""
    return HttpClient(transport=httpx2.ASGITransport(app=app), base_url=HOME)


def publish(app, monkeypatch, *documents):
    """Serve client descriptions, and count how often each is read."""
    reads = []

    def answer(request):
        reads.append(str(request.url))
        document = next((d for d in documents if d["client_id"] == str(request.url)), None)
        return httpx2.Response(200, json=document) if document else httpx2.Response(404)

    monkeypatch.setattr(
        app.state.app_sign_in,
        "http_client",
        lambda: HttpClient(transport=httpx2.MockTransport(answer)),
    )
    return reads


class Attempt:
    """The steps of one sign-in, done by hand so that each can be bent."""

    def __init__(self, http, client_id, redirect_uri, **extra):
        self.http, self.client_id, self.redirect_uri, self.extra = (
            http,
            client_id,
            redirect_uri,
            extra,
        )
        self.verifier = secrets.token_urlsafe(48)

    async def start(self, **changes):
        challenge = hashlib.sha256(self.verifier.encode()).digest()
        query = {
            "response_type": "code",
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "code_challenge": base64.urlsafe_b64encode(challenge).decode().rstrip("="),
            "code_challenge_method": "S256",
            "state": "kept & returned",
            "resource": HOME + "/mcp",
            **changes,
        }
        query = {key: value for key, value in query.items() if value is not None}
        return await self.http.get("/oauth/authorize?" + urlencode(query))

    async def request_id(self, **changes):
        response = await self.start(**changes)
        assert response.status_code == 302, response.text
        target = response.headers["location"]
        assert target.startswith(HOME + "/connect/"), target
        return target.rsplit("/", 1)[1]

    async def decide(self, person, approve=True, read_only=False, request_id=None):
        request_id = request_id or await self.request_id()
        response = await person.post(
            f"/api/connect/{request_id}", json={"approve": approve, "read_only": read_only}
        )
        assert response.status_code == 200, response.text
        target = response.json()["redirect_url"]
        return {key: value[0] for key, value in parse_qs(urlsplit(target).query).items()}

    async def token(self, **form):
        return await self.http.post(
            "/oauth/token", data={"client_id": self.client_id, **self.extra, **form}
        )

    async def exchange(self, code, **changes):
        return await self.token(
            **{
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.redirect_uri,
                "code_verifier": self.verifier,
                **changes,
            }
        )

    async def refresh(self, token, **changes):
        return await self.token(
            **{"grant_type": "refresh_token", "refresh_token": token, **changes}
        )

    async def connect(self, person, **choices):
        answer = await self.decide(person, **choices)
        response = await self.exchange(answer["code"])
        assert response.status_code == 200, response.text
        return response.json()


async def register(http, **values):
    body = {
        "client_name": "Desk agent",
        "redirect_uris": [CALLBACK],
        "token_endpoint_auth_method": "none",
        "grant_types": ["authorization_code", "refresh_token"],
        **values,
    }
    return await http.post("/oauth/register", json=body)


async def tools(http, token):
    """List tools as an AI client with this token would."""
    return await http.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
        },
    )


async def names(http, token):
    response = await tools(http, token)
    assert response.status_code == 200, response.text
    return {
        tool["name"].split("__")[-1].rsplit("_", 1)[0]
        for tool in response.json()["result"]["tools"]
    }


class Memory:
    def __init__(self):
        self.tokens = self.client = None

    async def get_tokens(self):
        return self.tokens

    async def set_tokens(self, tokens):
        self.tokens = tokens

    async def get_client_info(self):
        return self.client

    async def set_client_info(self, client):
        self.client = client


@pytest.mark.parametrize("described", [False, True], ids=["registers", "describes itself"])
async def test_a_standard_client_connects_by_itself(reeve, monkeypatch, described):
    app, http = reeve
    seed_upstream(app)
    connect_fake_upstream(app, monkeypatch)
    allow_changes(app)
    publish(app, monkeypatch, {**CLAUDE_CODE, "redirect_uris": ["http://127.0.0.1/callback"]})
    memory, visited = Memory(), []

    async def open_browser(url):
        visited.append(url)

    async def come_back():
        async with visitor(app) as browser:
            page = await browser.get(visited[-1])
        request_id = page.headers["location"].rsplit("/", 1)[1]
        shown = (await http.get(f"/api/connect/{request_id}")).json()
        assert shown["client_name"] == ("Claude Code" if described else "Desk agent")
        assert shown["verified_host"] == ("claude.ai" if described else None)
        assert shown["sends_to"] == "this computer" and shown["local"]
        decided = await http.post(f"/api/connect/{request_id}", json={"approve": True})
        query = parse_qs(urlsplit(decided.json()["redirect_url"]).query)
        return AuthorizationCodeResult(
            code=query["code"][0], state=query["state"][0], iss=query["iss"][0]
        )

    provider = OAuthClientProvider(
        HOME + "/mcp",
        OAuthClientMetadata(client_name="Desk agent", redirect_uris=[CALLBACK]),
        memory,
        open_browser,
        come_back,
        client_metadata_url=CLAUDE_CODE["client_id"] if described else None,
    )
    async with (
        HttpClient(transport=httpx2.ASGITransport(app=app), auth=provider) as transport,
        Client(streamable_http_client(HOME + "/mcp", http_client=transport), cache=None) as client,
    ):
        found = {tool.name for tool in (await client.list_tools()).tools}
        create = next(name for name in found if "__create_product_" in name)
        assert not (await client.call_tool(create, {"name": "Tea"})).is_error
    assert len(visited) == 1 and memory.tokens.refresh_token
    with app.state.db.session() as session:
        app_key = session.scalar(select(ApiKey).where(ApiKey.kind == "app"))
        assert app_key.name == ("Claude Code" if described else "Desk agent")
        assert app_key.last_used_at
        audit = session.scalar(select(Audit).where(Audit.outcome == "success"))
        assert audit.user_name == "Administrator"
        # Nothing that works as a credential is stored in the clear.
        rows = [row.token_hash for row in session.scalars(select(AppToken))]
        assert memory.tokens.access_token not in rows and len(rows) == 2


async def test_clients_are_told_where_to_sign_in(reeve):
    app, http = reeve
    async with visitor(app) as client:
        refused = await client.post("/mcp", json={})
        assert refused.status_code == 401
        header = refused.headers["www-authenticate"]
        address = header.split('resource_metadata="')[1].split('"')[0]
        assert address == HOME + "/.well-known/oauth-protected-resource/mcp"
        assert "invalid_token" not in header
        stale = await tools(client, "reeveapp_unknown")
        assert 'error="invalid_token"' in stale.headers["www-authenticate"]
        resource = (await client.get(address)).json()
        assert resource["resource"] == HOME + "/mcp"
        assert resource["authorization_servers"] == [HOME]
        server = (await client.get("/.well-known/oauth-authorization-server")).json()
    assert server["issuer"] == HOME
    assert server["code_challenge_methods_supported"] == ["S256"]
    assert server["client_id_metadata_document_supported"] is True
    assert server["authorization_response_iss_parameter_supported"] is True
    assert "none" in server["token_endpoint_auth_methods_supported"]


@pytest.mark.parametrize(
    ("document", "redirect", "shown"),
    [
        (CLAUDE, CLAUDE["redirect_uris"][0], "claude.ai"),
        (CLAUDE_CODE, "http://localhost:51234/callback", "this computer"),
        (CHATGPT, CHATGPT["redirect_uris"][0], "chatgpt.com"),
    ],
    ids=["Claude", "Claude Code", "ChatGPT"],
)
async def test_the_documents_of_real_clients_work(reeve, monkeypatch, document, redirect, shown):
    app, http = reeve
    reads = publish(app, monkeypatch, document)
    async with visitor(app) as client:
        attempt = Attempt(client, document["client_id"], redirect)
        request_id = await attempt.request_id()
        described = (await http.get(f"/api/connect/{request_id}")).json()
        assert described["client_name"] == document["client_name"]
        assert described["verified_host"] == urlsplit(document["client_id"]).hostname
        assert described["sends_to"] == shown
        answer = await attempt.decide(http, request_id=request_id)
        assert answer["state"] == "kept & returned" and answer["iss"] == HOME
        assert (await attempt.exchange(answer["code"])).status_code == 200
    # The document is not fetched again for every step.
    assert len(reads) == 1


async def test_a_refusal_is_reported_to_the_client(reeve):
    app, http = reeve
    async with visitor(app) as client:
        client_id = (await register(client)).json()["client_id"]
        attempt = Attempt(client, client_id, CALLBACK)
        answer = await attempt.decide(http, approve=False)
        assert answer == {"error": "access_denied", "state": "kept & returned", "iss": HOME}
        # Errors found before the person is asked name the sender too.
        response = await attempt.start(resource="https://other.example.com/mcp")
        query = parse_qs(urlsplit(response.headers["location"]).query)
        assert query["error"] == ["invalid_target"] and query["iss"] == [HOME]
    with app.state.db.session() as session:
        assert session.scalar(select(ApiKey)) is None


@pytest.mark.parametrize(
    "changes",
    [
        {"redirect_uri": "https://evil.example.com/callback"},
        {"redirect_uri": "http://127.0.0.1:43110/other"},
        {"redirect_uri": "http://127.0.0.1.evil.example.com/callback"},
        {"client_id": "unknown"},
        {"client_id": "https://missing.example.com/client.json"},
    ],
)
async def test_nobody_is_sent_to_an_address_that_was_not_registered(reeve, monkeypatch, changes):
    app, _ = reeve
    publish(app, monkeypatch)
    async with visitor(app) as client:
        client_id = (await register(client)).json()["client_id"]
        response = await Attempt(client, client_id, CALLBACK).start(**changes)
    assert response.headers["location"] == HOME + "/connect/invalid"


async def test_codes_need_the_right_verifier_client_and_address(reeve):
    app, http = reeve
    async with visitor(app) as client:
        first = Attempt(client, (await register(client)).json()["client_id"], CALLBACK)
        second = Attempt(client, (await register(client)).json()["client_id"], CALLBACK)
        code = (await first.decide(http))["code"]
        for wrong in (
            {"code_verifier": secrets.token_urlsafe(48)},
            {"client_id": second.client_id},
            {"redirect_uri": "http://127.0.0.1:43111/callback"},
        ):
            assert (await first.exchange(code, **wrong)).status_code == 400, wrong
        assert (await first.exchange("guess")).status_code == 400
        assert (await first.exchange(code)).status_code == 200


async def test_a_code_works_once_and_a_second_use_ends_the_access(reeve):
    app, http = reeve
    async with visitor(app) as client:
        attempt = Attempt(client, (await register(client)).json()["client_id"], CALLBACK)
        code = (await attempt.decide(http))["code"]
        issued = (await attempt.exchange(code)).json()
        assert (await tools(client, issued["access_token"])).status_code == 200
        assert (await attempt.exchange(code)).status_code == 400
        assert (await tools(client, issued["access_token"])).status_code == 401
        assert (await attempt.refresh(issued["refresh_token"])).status_code == 400


async def test_simultaneous_exchanges_never_give_two_answers(reeve):
    app, http = reeve
    async with visitor(app) as client:
        attempt = Attempt(client, (await register(client)).json()["client_id"], CALLBACK)
        code = (await attempt.decide(http))["code"]
        answers = await asyncio.gather(*(attempt.exchange(code) for _ in range(5)))
        assert sorted(answer.status_code for answer in answers) == [200, 400, 400, 400, 400]
    with app.state.db.session() as session:
        (key,) = session.scalars(select(ApiKey))
        assert key.revoked_at


async def test_two_pages_cannot_both_decide(reeve):
    app, http = reeve
    async with visitor(app) as client:
        attempt = Attempt(client, (await register(client)).json()["client_id"], CALLBACK)
        path = f"/api/connect/{await attempt.request_id()}"
        answers = await asyncio.gather(*(http.post(path, json={"approve": True}) for _ in range(4)))
        assert sorted(answer.status_code for answer in answers) == [200, 404, 404, 404]


async def test_codes_and_requests_run_out(reeve):
    app, http = reeve
    async with visitor(app) as client:
        attempt = Attempt(client, (await register(client)).json()["client_id"], CALLBACK)
        code = (await attempt.decide(http))["code"]
        waiting = await attempt.request_id()
        with app.state.db.session() as session:
            for row in session.scalars(select(SignInRequest)):
                row.expires_at = now() - timedelta(seconds=1)
        assert (await attempt.exchange(code)).status_code == 400
        ended = await http.post(f"/api/connect/{waiting}", json={"approve": True})
        assert ended.status_code == 404 and "Start again" in ended.json()["detail"]


async def test_a_request_is_decided_once_by_a_signed_in_person(reeve):
    app, http = reeve
    async with visitor(app) as client:
        attempt = Attempt(client, (await register(client)).json()["client_id"], CALLBACK)
        request_id = await attempt.request_id()
        path = f"/api/connect/{request_id}"
        assert (await client.get(path)).status_code == 401
        assert (await client.post(path, json={"approve": True})).status_code == 401
        without_token = await http.post(
            path, json={"approve": True}, headers={"X-CSRF-Token": "guess"}
        )
        assert without_token.status_code == 403
        await attempt.decide(http, request_id=request_id)
        assert (await http.post(path, json={"approve": True})).status_code == 404


async def test_refreshing_replaces_both_tokens(reeve):
    app, http = reeve
    async with visitor(app) as client:
        attempt = Attempt(client, (await register(client)).json()["client_id"], CALLBACK)
        first = await attempt.connect(http)
        second = (await attempt.refresh(first["refresh_token"])).json()
        assert second["refresh_token"] != first["refresh_token"]
        assert (await tools(client, second["access_token"])).status_code == 200
        # A lost answer makes honest clients ask again within moments.
        assert (await attempt.refresh(first["refresh_token"])).status_code == 200
        with app.state.db.session() as session:
            for row in session.scalars(select(AppToken).where(AppToken.replaced_at.is_not(None))):
                row.replaced_at = now() - timedelta(minutes=5)
        # Much later it can only be a copy, so everything that came from it ends.
        assert (await attempt.refresh(first["refresh_token"])).status_code == 400
        assert (await tools(client, second["access_token"])).status_code == 401
        assert (await attempt.refresh(second["refresh_token"])).status_code == 400


async def test_access_ends_with_the_token_the_person_and_the_address(reeve):
    app, http = reeve
    async with visitor(app) as client:
        attempt = Attempt(client, (await register(client)).json()["client_id"], CALLBACK)
        issued = await attempt.connect(http)
        access = issued["access_token"]
        # The two kinds of token are not interchangeable.
        assert (await tools(client, issued["refresh_token"])).status_code == 401
        assert (await attempt.refresh(access)).status_code == 400

        def change(**values):
            with app.state.db.session() as session:
                key = session.scalar(select(ApiKey).where(ApiKey.kind == "app"))
                for name, value in values.items():
                    setattr(key, name, value)

        # A token for another address must not work here, even with the same database.
        change(audience="https://old.example.com/mcp")
        assert (await tools(client, access)).status_code == 401
        # Refreshing must not hide that, or the client would never ask to sign in again.
        assert (await attempt.refresh(issued["refresh_token"])).status_code == 400
        change(audience=HOME + "/mcp")
        assert (await tools(client, access)).status_code == 200
        with app.state.db.session() as session:
            row = session.scalar(select(AppToken).where(AppToken.kind == "access"))
            row.expires_at = now() - timedelta(seconds=1)
        assert (await tools(client, access)).status_code == 401
        renewed = (await attempt.refresh(issued["refresh_token"])).json()["access_token"]
        assert (await tools(client, renewed)).status_code == 200


async def test_people_see_and_end_their_apps_next_to_their_keys(reeve):
    app, http = reeve
    async with visitor(app) as client:
        attempt = Attempt(client, (await register(client)).json()["client_id"], CALLBACK)
        issued = await attempt.connect(http, read_only=True)
        (listed,) = (await http.get("/api/keys")).json()
        assert (listed["name"], listed["kind"], listed["read_only"]) == ("Desk agent", "app", True)
        assert (await http.delete(f"/api/keys/{listed['id']}")).status_code == 200
        assert (await tools(client, issued["access_token"])).status_code == 401
        assert (await attempt.refresh(issued["refresh_token"])).status_code == 400


async def test_a_client_can_disconnect_itself(reeve):
    app, http = reeve
    async with visitor(app) as client:
        client_id = (await register(client)).json()["client_id"]
        other_id = (await register(client)).json()["client_id"]
        issued = await Attempt(client, client_id, CALLBACK).connect(http)
        form = {"token": issued["refresh_token"], "token_type_hint": "refresh_token"}
        await client.post("/oauth/revoke", data={"client_id": other_id, **form})
        assert (await tools(client, issued["access_token"])).status_code == 200
        await client.post("/oauth/revoke", data={"client_id": client_id, **form})
        assert (await tools(client, issued["access_token"])).status_code == 401


async def test_refreshing_does_not_need_the_clients_own_site(reeve, monkeypatch):
    app, http = reeve
    publish(app, monkeypatch, CLAUDE)
    async with visitor(app) as client:
        attempt = Attempt(client, CLAUDE["client_id"], CLAUDE["redirect_uris"][0])
        issued = await attempt.connect(http)
        app.state.app_sign_in.documents.clear()
        reads = publish(app, monkeypatch)
        # Some clients repeat the scope they once asked for.
        renewed = await attempt.refresh(issued["refresh_token"], scope="offline_access")
        assert renewed.status_code == 200, renewed.text
        assert reads == []


async def test_deactivated_people_get_no_new_tokens(reeve):
    app, http = reeve
    member, user = await member_client_at_home(app, http)
    async with visitor(app) as client:
        attempt = Attempt(client, (await register(client)).json()["client_id"], CALLBACK)
        issued = await attempt.connect(member)
        code = (await attempt.decide(member))["code"]
        await http.patch(f"/api/members/{user['id']}", json={"active": False})
        assert (await attempt.refresh(issued["refresh_token"])).status_code == 400
        assert (await attempt.exchange(code)).status_code == 400
    await member.aclose()


async def test_clients_may_name_themselves_in_the_header_alone(reeve):
    app, http = reeve
    async with visitor(app) as client:
        registered = (
            await register(client, token_endpoint_auth_method="client_secret_basic")
        ).json()
        attempt = Attempt(client, registered["client_id"], CALLBACK)
        code = (await attempt.decide(http))["code"]
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": CALLBACK,
            "code_verifier": attempt.verifier,
        }
        for secret, status in (("wrong", 401), (registered["client_secret"], 200)):
            answer = await client.post(
                "/oauth/token", data=form, auth=(registered["client_id"], secret)
            )
            assert answer.status_code == status, answer.text


async def test_secrets_of_registered_clients_are_checked_and_sealed(reeve):
    app, http = reeve
    async with visitor(app) as client:
        registered = (
            await register(client, token_endpoint_auth_method="client_secret_post")
        ).json()
        secret = registered["client_secret"]
        attempt = Attempt(client, registered["client_id"], CALLBACK)
        code = (await attempt.decide(http))["code"]
        assert (await attempt.exchange(code)).status_code == 401
        assert (await attempt.exchange(code, client_secret="wrong")).status_code == 401
        assert (await attempt.exchange(code, client_secret=secret)).status_code == 200
    with app.state.db.session() as session:
        assert secret not in session.scalar(select(OAuthClient)).secret

    # A new secret key takes the clients' secrets along.
    app_sign_in, client_id = app.state.app_sign_in, registered["client_id"]
    changed = Vault("b" * 48, (app.state.settings.secret_key,))
    renew_credentials(app.state.db, changed)
    assert await app_sign_in.get_client(client_id) is None
    app_sign_in.vault = changed
    assert (await app_sign_in.get_client(client_id)).client_secret == secret


async def test_an_app_can_be_limited_to_looking_things_up(reeve, monkeypatch):
    app, http = reeve
    seed_upstream(app)
    dispatched = connect_fake_upstream(app, monkeypatch)
    allow_changes(app)
    async with visitor(app) as client:
        attempt = Attempt(client, (await register(client)).json()["client_id"], CALLBACK)
        access = (await attempt.connect(http, read_only=True))["access_token"]
        assert await names(client, access) == {"list_orders"}
        assert await create_product_is_refused(client, HOME, access)
    assert dispatched == []


async def test_members_connect_with_their_own_access(reeve):
    app, http = reeve
    seed_upstream(app)
    member, user = await member_client_at_home(app, http)
    async with visitor(app) as client:
        attempt = Attempt(client, (await register(client)).json()["client_id"], CALLBACK)
        issued = await attempt.connect(member)
        assert await names(client, issued["access_token"]) == {"list_orders"}
        await http.patch(f"/api/members/{user['id']}", json={"active": False})
        assert (await tools(client, issued["access_token"])).status_code == 401
    await member.aclose()


async def test_disconnecting_stops_what_the_app_asked_for(reeve, monkeypatch):
    app, http = reeve
    shop = replace_store(app, monkeypatch, refunds())
    await connect(http)
    async with visitor(app) as client:
        attempt = Attempt(client, (await register(client)).json()["client_id"], CALLBACK)
        issued = await attempt.connect(http)
        headers = {"Authorization": f"Bearer {issued['access_token']}"}
        async with (
            HttpClient(transport=httpx2.ASGITransport(app=app), headers=headers) as transport,
            Client(streamable_http_client(HOME + "/mcp", http_client=transport), cache=None) as mcp,
        ):
            ticket = await mcp.call_tool(tool("refund_order"), REFUND)
        (item,) = (await http.get("/api/approvals")).json()["items"]
        assert item["client"] == "Desk agent" and item["requested_by"] == "Administrator"
        path = f"/api/approvals/{ticket.structured_content['approval_id']}/approve"
        # The app's own token is no way to say yes.
        assert (await client.post(path, json={}, headers=headers)).status_code == 401
        (key,) = (await http.get("/api/keys")).json()
        await http.delete(f"/api/keys/{key['id']}")
        answer = await http.post(path, json={"version": item["version"]})
        assert answer.json().get("status") != "done"
    assert shop.changes == []


async def member_client_at_home(app, http):
    link = (await http.post("/api/invites", json={"email": "member@example.test"})).json()[
        "invite_url"
    ]
    member = visitor(app)
    accepted = await member.post(
        "/api/auth/accept-invite",
        json={
            "token": link.rsplit("/", 1)[1],
            "name": "Member",
            "password": secrets.token_urlsafe(18),
        },
    )
    member.headers["X-CSRF-Token"] = accepted.json()["csrf_token"]
    return member, accepted.json()["user"]


async def test_a_personal_key_is_never_taken_for_an_app(reeve, monkeypatch):
    app, http = reeve
    # Random keys can begin with anything.
    monkeypatch.setattr("reeve.app.random_token", lambda: "at_app_refresh_" + "x" * 30)
    key = (await http.post("/api/keys", json={"name": "Unlucky"})).json()["key"]
    async with visitor(app) as client:
        assert (await tools(client, key)).status_code == 200


async def test_registration_is_limited_and_open_to_browser_clients(reeve):
    app, _ = reeve
    async with visitor(app) as client:
        inspector = {"Origin": "http://localhost:6274"}
        checked = await client.options(
            "/oauth/token", headers={**inspector, "Access-Control-Request-Method": "POST"}
        )
        assert checked.headers["access-control-allow-origin"] == "*"
        # Everything that uses a cookie still refuses other sites.
        assert (await client.get("/api/auth/me", headers=inspector)).status_code == 403
        bad = await register(client, redirect_uris=["http://example.com/callback"])
        assert bad.status_code == 400 and bad.json()["error"] == "invalid_redirect_uri"
        long = await register(client, redirect_uris=[CALLBACK + "?" + "x" * 5000])
        assert long.status_code == 400
        answers = [(await register(client)).status_code for _ in range(12)]
    assert answers[0] == 201 and answers[-1] == 429


async def test_without_sign_in_clients_get_no_false_hints():
    app = create_app(
        Settings(
            database_url="sqlite:///:memory:",
            testing=True,
            secret_key=secrets.token_urlsafe(48),
            public_url=HOME,
            app_sign_in=False,
        )
    )
    async with app.router.lifespan_context(app), visitor(app) as client:
        refused = await client.post("/mcp", json={})
        assert refused.status_code == 401 and "www-authenticate" not in refused.headers
        found = await client.get("/.well-known/oauth-authorization-server")
        assert found.status_code == 404
        assert json.loads((await client.get("/api/health")).content)["app_sign_in"] is False
