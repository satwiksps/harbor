from datetime import timedelta

import pytest
from sqlalchemy import func, select

from reeve import cleanup
from reeve.cleanup import clean_up
from reeve.coordination import RateLimiter
from reeve.db import Database
from reeve.models import (
    ApiKey,
    Approval,
    AppToken,
    Audit,
    Invite,
    LoginSession,
    OAuthClient,
    RateLimit,
    SignInRequest,
    User,
    now,
)

NOW = now()


def ago(days):
    return NOW - timedelta(days=days)


@pytest.fixture
def db():
    database = Database("sqlite:///:memory:")
    database.migrate(testing=True)
    with database.session() as session:
        session.add(User(id="asha", email="a@example.test", name="Asha", password_hash="x"))
    return database


def add(db, *rows):
    with db.session() as session:
        for row in rows:
            session.add(row)
            session.flush()


def ids(db, model):
    with db.session() as session:
        return set(session.scalars(select(model.id)))


def activity(name, days):
    return Audit(
        id=name,
        user_id="asha",
        user_name="Asha",
        user_email="a@example.test",
        server_name="Store",
        tool_name="list_orders",
        outcome="success",
        request_id=name,
        timestamp=ago(days),
    )


def sign_in(name, expires, revoked=None):
    return LoginSession(
        id=name,
        token_hash=name,
        user_id="asha",
        expires_at=ago(expires),
        revoked_at=None if revoked is None else ago(revoked),
    )


def test_activity_is_kept_for_the_configured_time(db):
    add(db, activity("recent", 1), activity("edge", 29), activity("old", 31))
    assert clean_up(db, 30, NOW)["activity records"] == 1
    assert ids(db, Audit) == {"recent", "edge"}


def test_zero_days_keeps_all_activity(db):
    add(db, activity("ancient", 4000))
    clean_up(db, 0, NOW)
    assert ids(db, Audit) == {"ancient"}


def test_ended_sign_ins_and_invitations_go_after_a_week(db):
    add(
        db,
        sign_in("current", expires=-1),
        sign_in("just-expired", expires=2),
        sign_in("expired", expires=8),
        sign_in("revoked", expires=-1, revoked=8),
        Invite(id="open", email="b@example.test", role="member", token_hash="1", expires_at=ago(-1)),
        Invite(id="expired", email="c@example.test", role="member", token_hash="2", expires_at=ago(9)),
        Invite(
            id="accepted",
            email="d@example.test",
            role="member",
            token_hash="3",
            expires_at=ago(-1),
            accepted_at=ago(8),
        ),
    )
    removed = clean_up(db, 90, NOW)
    assert removed["sign-ins"] == 2 and removed["invitations"] == 2
    assert ids(db, LoginSession) == {"current", "just-expired"}
    assert ids(db, Invite) == {"open"}


def request(name, **values):
    return Approval(
        **{
            "id": name,
            "user_id": "asha",
            "user_name": "Asha",
            "client": "Claude",
            "server_id": "shop",
            "server_name": "Shop",
            "tool": "refund_order",
            "public_name": "shop__refund_order",
            "target_hash": "target",
            "same_request": name,
            "arguments": {"note": "for Meera"},
            "title": "Refund 100.00 INR",
            "changes": [],
            "notes": [],
            "rules": [],
            "second_person": False,
            "created_at": ago(1),
            "expires_at": ago(-1),
            **values,
        }
    )


def test_approvals_settle_and_then_forget_the_details(db):
    done = {"status": "done", "same_request": None, "result": {"content": []}}
    add(
        db,
        request("open"),
        request("late", expires_at=ago(0.5)),
        request("stopped", status="running", decided_at=ago(0.5)),
        request("recent", **done, decided_at=ago(3)),
        request("settled", **done, decided_at=ago(8), created_at=ago(9), expires_at=ago(8)),
        request("ancient", **done, decided_at=ago(100), created_at=ago(100)),
    )
    assert clean_up(db, 90, NOW)["approvals"] == 1
    with db.session() as session:
        rows = {row.id: row for row in session.scalars(select(Approval))}
    assert {name: row.status for name, row in rows.items()} == {
        "open": "waiting",
        "late": "expired",
        "stopped": "unclear",
        "recent": "done",
        "settled": "done",
    }
    # The same request can be made again once the first one is out of the way.
    assert rows["late"].same_request is None and rows["open"].same_request
    assert rows["recent"].arguments and rows["open"].arguments
    assert rows["settled"].arguments is None and rows["settled"].result is None
    assert rows["settled"].title == "Refund 100.00 INR"


def connection(name, client_id, expires, revoked=None):
    return ApiKey(
        id=name,
        user_id="asha",
        name="Desk agent",
        prefix="",
        token_hash=name,
        kind="app",
        client_id=client_id,
        expires_at=ago(expires),
        revoked_at=None if revoked is None else ago(revoked),
    )


def test_apps_are_forgotten_once_nobody_uses_them(db):
    def app(name, created, used=None):
        return OAuthClient(
            id=name,
            details={},
            created_at=ago(created),
            last_used_at=None if used is None else ago(used),
        )

    def asked(name, created):
        return SignInRequest(
            id=name,
            client_id="new",
            client_name="Desk agent",
            redirect_uri="http://127.0.0.1/callback",
            redirect_given=True,
            code_challenge="x",
            created_at=ago(created),
            expires_at=ago(created),
        )

    add(
        db,
        *(app("new", 1), app("never-used", 91), app("lately", 300, 5)),
        *(app("connected", 300, 100), app("ended", 300, 100), app("idle", 300, 100)),
        connection("k1", "connected", expires=-20),
        connection("k2", "ended", expires=-20, revoked=1),
        connection("k3", "idle", expires=1),
        connection("k4", "https://claude.ai/oauth/client", expires=-20),
        asked("today", 0.5),
        asked("yesterday", 1.5),
        *(
            AppToken(id=name, key_id="k1", kind="refresh", token_hash=name, expires_at=ago(days))
            for name, days in (("current", -20), ("over", 1))
        ),
    )
    removed = clean_up(db, 90, NOW)
    assert ids(db, OAuthClient) == {"new", "lately", "connected"} and removed["unused apps"] == 3
    assert ids(db, SignInRequest) == {"today"} and ids(db, AppToken) == {"current"}
    # What a person connected stays visible to them.
    assert ids(db, ApiKey) == {"k1", "k2", "k3", "k4"}


def test_large_backlogs_are_removed_in_batches(db, monkeypatch):
    monkeypatch.setattr(cleanup, "BATCH", 3)
    add(db, *(activity(f"old-{i}", 100) for i in range(10)), activity("recent", 1))
    assert clean_up(db, 90, NOW)["activity records"] == 10
    assert ids(db, Audit) == {"recent"}


def test_finished_rate_limits_are_removed(db):
    from sqlalchemy import literal

    RateLimiter(db, lambda: literal(1000.0)).check("long ago", 10)
    RateLimiter(db).check("just now", 10)
    assert clean_up(db, 90)["limits"] == 1
    with db.session() as session:
        assert session.scalar(select(func.count()).select_from(RateLimit)) == 1
