import asyncio
import threading
import time
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from reeve import app as app_module
from reeve import db as db_module
from reeve.app import create_app
from reeve.db import Database
from reeve.models import Upstream, User
from tests.test_postgres_concurrency import postgres_app as postgres_app


def unavailable(message):
    return OperationalError("SELECT 1", {}, Exception(message))


@pytest.fixture
def clock(monkeypatch):
    state = SimpleNamespace(now=0.0, slept=[])

    def sleep(seconds):
        state.slept.append(seconds)
        state.now += seconds

    monkeypatch.setattr(
        db_module, "time", SimpleNamespace(monotonic=lambda: state.now, sleep=sleep)
    )
    return state


def refuse(monkeypatch, database, message, times):
    connect, attempts = database.engine.connect, []

    def flaky():
        attempts.append(1)
        if len(attempts) <= times:
            raise unavailable(message)
        return connect()

    monkeypatch.setattr(database, "engine", SimpleNamespace(connect=flaky))
    return attempts


def test_startup_waits_for_a_database_that_is_still_starting(monkeypatch, clock, caplog):
    database = Database("sqlite:///:memory:")
    attempts = refuse(monkeypatch, database, "connection refused", times=3)
    with caplog.at_level("INFO", logger="uvicorn.error"):
        database.wait_until_ready()
    assert len(attempts) == 4 and clock.slept == [0.5, 1.0, 2.0]
    assert [record.message for record in caplog.records] == [
        "Waiting for the database to accept connections",
        "Database is ready",
    ]


def test_startup_gives_up_after_the_deadline(monkeypatch, clock):
    database = Database("sqlite:///:memory:")
    refuse(monkeypatch, database, "connection refused", times=1000)
    with pytest.raises(OperationalError):
        database.wait_until_ready(timeout=20)
    assert 10 < clock.now < 20


@pytest.mark.parametrize(
    "message",
    ['password authentication failed for user "reeve"', 'database "reeve" does not exist'],
)
def test_wrong_connection_settings_fail_immediately(monkeypatch, clock, message):
    database = Database("sqlite:///:memory:")
    attempts = refuse(monkeypatch, database, message, times=1000)
    with pytest.raises(OperationalError):
        database.wait_until_ready()
    assert len(attempts) == 1 and clock.slept == []


async def test_copies_starting_together_migrate_once(postgres_app):
    url = postgres_app.state.settings.database_url
    with postgres_app.state.db.engine.begin() as connection:
        schema = connection.scalar(text("SELECT current_schema()"))
        connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    failures = []

    def start():
        database = Database(url)
        try:
            database.migrate()
            with database.session() as session:
                assert session.scalars(select(User)).all() == []
        except Exception as exc:
            failures.append(exc)
        finally:
            database.engine.dispose()

    copies = [threading.Thread(target=start) for _ in range(3)]
    for copy in copies:
        copy.start()
    for copy in copies:
        copy.join(timeout=30)
    assert failures == []


async def test_copies_starting_together_create_one_administrator(postgres_app, monkeypatch):
    def slow_hash(password):
        # Long enough for every copy to look for an existing administrator first.
        time.sleep(1)
        return "x"

    monkeypatch.setattr(app_module, "hash_password", slow_hash)
    original = postgres_app.state.settings
    with postgres_app.state.db.engine.begin() as connection:
        schema = connection.scalar(text("SELECT current_schema()"))
        connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    settings = original.model_copy(
        update={
            "testing": False,
            "initial_connections": '[{"name": "Store", "slug": "store", '
            '"url": "http://fixture-upstream:8001/mcp", "credential": "token"}]',
        }
    )
    failures = []

    def start():
        async def once():
            app = create_app(settings.model_copy())
            async with app.router.lifespan_context(app):
                pass

        try:
            asyncio.run(once())
        except Exception as exc:
            failures.append(exc)

    copies = [threading.Thread(target=start) for _ in range(3)]
    for copy in copies:
        copy.start()
    for copy in copies:
        await asyncio.to_thread(copy.join, 40)
    assert failures == []
    with postgres_app.state.db.session() as session:
        assert len(session.scalars(select(User)).all()) == 1
        assert len(session.scalars(select(Upstream)).all()) == 1
