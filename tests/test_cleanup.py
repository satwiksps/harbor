from datetime import timedelta

import pytest
from sqlalchemy import func, select

from reeve import cleanup
from reeve.cleanup import clean_up
from reeve.coordination import RateLimiter
from reeve.db import Database
from reeve.models import Audit, Confirmation, Invite, LoginSession, RateLimit, User, now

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


def test_a_sign_in_outlives_its_recent_approval(db):
    add(db, sign_in("old", expires=8), sign_in("used", expires=8))
    for name, session_id, days in (("done", "old", 8), ("recent", "used", 3)):
        add(
            db,
            Confirmation(
                id=name,
                user_id="asha",
                session_id=session_id,
                tool_name="create_product",
                arguments={},
                expires_at=ago(days),
            ),
        )
    clean_up(db, 90, NOW)
    assert ids(db, Confirmation) == {"recent"}
    assert ids(db, LoginSession) == {"used"}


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
