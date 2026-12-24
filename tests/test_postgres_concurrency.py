"""Opt-in row-lock regressions against an explicitly supplied disposable PostgreSQL.

Set TEST_POSTGRES_URL to a PostgreSQL SQLAlchemy URL. Each case owns a random
schema and removes only that schema. No deployment credentials are discovered.
The two HTTP requests run on independent event loops so synchronous database
queries genuinely contend, as they can across production workers.
"""

import asyncio
import os
import secrets
from contextlib import contextmanager
from datetime import timedelta
from threading import Barrier, Lock
from uuid import uuid4

import httpx2
import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema

from reeve.app import create_app
from reeve.approvals import Finished, seen_version
from reeve.config import Settings
from reeve.models import (
    ApiKey,
    Approval,
    Invite,
    LoginSession,
    SignInRequest,
    Upstream,
    User,
    now,
)
from reeve.oauth import AppSignIn
from reeve.security import csrf, digest


@pytest.fixture
async def postgres_app(tmp_path):
    configured = os.getenv("TEST_POSTGRES_URL")
    if not configured:
        pytest.skip("Set TEST_POSTGRES_URL to run isolated PostgreSQL concurrency checks")
    url = make_url(configured)
    if url.get_backend_name() != "postgresql":
        pytest.fail("TEST_POSTGRES_URL must use PostgreSQL")
    schema = "audit_concurrency_" + uuid4().hex
    control = create_engine(url)
    with control.begin() as connection:
        connection.execute(CreateSchema(schema))
    scoped = url.update_query_dict(
        {"options": f"-csearch_path={schema} -clock_timeout=10000 -cstatement_timeout=15000"}
    )
    settings = Settings(
        database_url=scoped.render_as_string(hide_password=False),
        testing=True,
        secret_key=secrets.token_urlsafe(48),
        admin_email="admin@example.test",
        admin_password=secrets.token_urlsafe(24),
        public_url="http://testserver",
        allowed_internal_hosts="fixture-upstream",
        initial_connections="[]",
    )
    app = create_app(settings)
    started, stopped = asyncio.Event(), asyncio.Event()

    async def lifespan():
        async with app.router.lifespan_context(app):
            started.set()
            await stopped.wait()

    task = asyncio.create_task(lifespan())
    try:
        ready = asyncio.create_task(started.wait())
        done, _ = await asyncio.wait({task, ready}, return_when=asyncio.FIRST_COMPLETED)
        if task in done:
            ready.cancel()
            await task
            pytest.fail("Application lifespan ended before startup")
        yield app
    finally:
        stopped.set()
        try:
            await task
        finally:
            app.state.db.engine.dispose()
            with control.begin() as connection:
                connection.execute(DropSchema(schema, cascade=True))
            control.dispose()


@contextmanager
def simultaneous_row_locks(app, table):
    """Release both requests immediately before their real locking SELECTs."""
    barrier = Barrier(2, timeout=10)
    arrivals = []
    mutex = Lock()

    def before_query(connection, cursor, statement, parameters, context, executemany):
        if f"FROM {table}" in statement and "FOR UPDATE" in statement:
            with mutex:
                arrivals.append(connection)
            barrier.wait()

    event.listen(app.state.db.engine, "before_cursor_execute", before_query)
    try:
        yield arrivals
    finally:
        event.remove(app.state.db.engine, "before_cursor_execute", before_query)


async def competing_posts(app, path, body, cookie=None, headers=None):
    def request():
        async def perform():
            async with httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=app),
                base_url="http://testserver",
                headers=headers,
                cookies={"reeve_session": cookie} if cookie else None,
            ) as client:
                result = await client.post(path, json=body)
                identity = None
                if result.status_code == 200:
                    identity = (await client.get("/api/auth/me")).json()
                return result, identity

        return asyncio.run(perform())

    return await asyncio.wait_for(
        asyncio.gather(asyncio.to_thread(request), asyncio.to_thread(request)), timeout=25
    )


async def test_concurrent_invitation_acceptance_creates_one_user_and_session(postgres_app):
    app = postgres_app
    token = secrets.token_urlsafe(32)
    with app.state.db.session() as session:
        invitation = Invite(
            email="invited@example.test",
            role="member",
            token_hash=digest(token),
            expires_at=now() + timedelta(hours=1),
        )
        session.add(invitation)
        session.flush()
        invitation_id = invitation.id

    with simultaneous_row_locks(app, "invites") as arrivals:
        results = await competing_posts(
            app,
            "/api/auth/accept-invite",
            {"token": token, "name": "Invited Member", "password": secrets.token_urlsafe(24)},
        )
    assert len(arrivals) == 2 and arrivals[0] is not arrivals[1]
    assert sorted(result.status_code for result, _ in results) == [200, 404]
    accepted, identity = next(item for item in results if item[0].status_code == 200)
    rejected, _ = next(item for item in results if item[0].status_code == 404)
    assert identity == accepted.json()
    assert identity["user"]["role"] == "member"
    assert "set-cookie" not in rejected.headers
    with app.state.db.session() as session:
        users = list(session.scalars(select(User).where(User.email == "invited@example.test")))
        assert len(users) == 1
        assert users[0].id == identity["user"]["id"]
        assert (
            session.scalar(
                select(func.count())
                .select_from(LoginSession)
                .where(LoginSession.user_id == users[0].id)
            )
            == 1
        )
        assert session.get(Invite, invitation_id).accepted_at is not None


async def test_two_administrators_approving_at_once_run_one_call(postgres_app, monkeypatch):
    app = postgres_app
    cookie = secrets.token_urlsafe(32)
    with app.state.db.session() as session:
        user = session.scalar(select(User).where(User.email == "admin@example.test"))
        login = LoginSession(
            token_hash=digest(cookie), user_id=user.id, expires_at=now() + timedelta(hours=1)
        )
        approval = Approval(
            user_id=user.id,
            user_name=user.name,
            client="Claude",
            server_id="fixture",
            server_name="Fixture catalog",
            tool="create_product",
            public_name="fixture__create_product",
            target_hash="target",
            arguments={"name": "Exactly once"},
            title="Run create_product",
            expires_at=now() + timedelta(hours=1),
        )
        session.add_all([login, approval])
        session.flush()
        approval_id, login_id, version = approval.id, login.id, seen_version(approval)
    runs = []
    mutex = Lock()

    async def run(approval):
        with mutex:
            runs.append(approval.arguments)
        await asyncio.sleep(0.05)
        return Finished("done", {"content": []})

    original = app.state.gateway.approvals.approve
    monkeypatch.setattr(
        app.state.gateway.approvals, "approve", lambda _, *rest: original(run, *rest)
    )
    with simultaneous_row_locks(app, "approvals") as arrivals:
        results = await competing_posts(
            app,
            f"/api/approvals/{approval_id}/approve",
            {"version": version},
            cookie=cookie,
            headers={"X-CSRF-Token": csrf(app.state.settings.secret_key, login_id)},
        )
    assert len(arrivals) == 2 and arrivals[0] is not arrivals[1]
    assert sorted(result.status_code for result, _ in results) == [200, 409]
    assert runs == [{"name": "Exactly once"}]
    with app.state.db.session() as session:
        assert session.get(Approval, approval_id).status == "done"


async def test_concurrent_permission_edits_keep_both_changes(postgres_app):
    app = postgres_app
    token = secrets.token_urlsafe(32)
    with app.state.db.session() as session:
        admin = session.scalar(select(User))
        login = LoginSession(
            token_hash=digest(token), user_id=admin.id, expires_at=now() + timedelta(hours=1)
        )
        upstream = Upstream(
            name="Woo",
            slug="woo",
            url="http://fixture-upstream:8001/mcp",
            tools=[{"name": name, "inputSchema": {"type": "object"}} for name in ("one", "two")],
        )
        session.add_all([login, upstream])
        session.flush()
        headers = {"X-CSRF-Token": csrf(app.state.settings.secret_key, login.id)}
        path = f"/api/servers/{upstream.id}/tools/permissions"
        upstream_id = upstream.id

    def allow(tool):
        async def perform():
            async with httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=app),
                base_url="http://testserver",
                headers=headers,
                cookies={"reeve_session": token},
            ) as client:
                return await client.patch(path, json={"permissions": {tool: "read"}})

        return asyncio.run(perform())

    with simultaneous_row_locks(app, "upstreams") as arrivals:
        responses = await asyncio.wait_for(
            asyncio.gather(asyncio.to_thread(allow, "one"), asyncio.to_thread(allow, "two")), 25
        )
    assert len(arrivals) == 2
    assert [response.status_code for response in responses] == [200, 200]
    with app.state.db.session() as session:
        assert session.get(Upstream, upstream_id).permissions == {"one": "read", "two": "read"}


async def test_one_code_never_connects_two_apps(postgres_app):
    app = postgres_app
    sign_in = AppSignIn(app.state.db, app.state.settings, app.state.vault, None)
    code = secrets.token_urlsafe(32)
    client = await sign_in.returning_client("https://client.example.test/client.json")
    with app.state.db.session() as session:
        user = session.scalar(select(User))
        session.add(
            SignInRequest(
                id="request",
                client_id=client.client_id,
                client_name="Desk agent",
                redirect_uri="https://client.example.test/callback",
                redirect_given=True,
                code_challenge="x" * 43,
                expires_at=now() + timedelta(minutes=1),
                user_id=user.id,
                decided_at=now(),
                code_hash=digest(code),
            )
        )
    # Both have checked the code before either exchanges it.
    checked = await sign_in.load_authorization_code(client, code)
    barrier = Barrier(2, timeout=10)

    def exchange():
        barrier.wait()
        return sign_in._exchange_code(client, checked)

    answers = await asyncio.gather(*(asyncio.to_thread(exchange) for _ in range(2)))
    assert sorted(isinstance(answer, str) for answer in answers) == [False, True]
    with app.state.db.session() as session:
        (key,) = session.scalars(select(ApiKey))
        assert key.revoked_at, "the second use has to end what the first one got"
