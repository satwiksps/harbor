import threading
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from reeve import db as db_module
from reeve.db import Database
from reeve.models import User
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
