"""Shared limits and leases, checked on SQLite and, when configured, PostgreSQL."""

import os
import threading
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, literal, select, text
from sqlalchemy.engine import make_url

from reeve.coordination import Leadership, RateLimiter
from reeve.db import Database
from reeve.models import Base, RateLimit


@pytest.fixture(params=["sqlite", "postgresql"])
def copies(request, tmp_path):
    """Two connections to one database, as two copies of Reeve would have."""
    if request.param == "sqlite":
        url, control, schema = f"sqlite:///{tmp_path / 'shared.db'}", None, None
    else:
        configured = os.getenv("TEST_POSTGRES_URL")
        if not configured:
            pytest.skip("Set TEST_POSTGRES_URL to check coordination on PostgreSQL")
        schema = "coordination_" + uuid4().hex
        control = create_engine(configured)
        with control.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        url = (
            make_url(configured)
            .update_query_dict({"options": f"-csearch_path={schema}"})
            .render_as_string(hide_password=False)
        )
    pair = Database(url), Database(url)
    Base.metadata.create_all(pair[0].engine)
    yield pair
    for database in pair:
        database.engine.dispose()
    if control is not None:
        with control.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        control.dispose()


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return literal(self.now)


def refused(limiter, key="caller", limit=10):
    with pytest.raises(HTTPException) as error:
        limiter.check(key, limit)
    assert error.value.status_code == 429
    return int(error.value.headers["Retry-After"])


def test_copies_share_one_allowance(copies):
    clock = Clock()
    first, second = (RateLimiter(database, clock) for database in copies)
    for _ in range(5):
        first.check("caller", 10)
        second.check("caller", 10)
    assert refused(first) == refused(second) == 6
    first.check("someone else", 10)


def test_allowance_returns_gradually_and_refusals_cost_nothing(copies):
    clock = Clock()
    limiter = RateLimiter(copies[0], clock)
    for _ in range(10):
        limiter.check("caller", 10)
    for _ in range(20):
        assert refused(limiter) == 6
    clock.now += 3.5
    assert refused(limiter) == 3
    clock.now += 2.5
    limiter.check("caller", 10)
    assert refused(limiter) == 6
    clock.now += 3600
    for _ in range(10):
        limiter.check("caller", 10)
    refused(limiter)


@pytest.mark.parametrize("limit", [1, 7, 12, 30, 120])
def test_every_limit_allows_exactly_that_many_at_once(copies, limit):
    limiter = RateLimiter(copies[0], Clock())
    for _ in range(limit):
        limiter.check("caller", limit)
    refused(limiter, limit=limit)


def test_simultaneous_requests_cannot_exceed_the_limit(copies):
    limiters = [RateLimiter(database, Clock()) for database in copies]
    start, outcomes = threading.Barrier(16), []

    def request(limiter):
        start.wait()
        try:
            limiter.check("caller", 10)
            outcomes.append("accepted")
        except HTTPException:
            outcomes.append("refused")

    threads = [threading.Thread(target=request, args=(limiters[i % 2],)) for i in range(16)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert outcomes.count("accepted") == 10 and outcomes.count("refused") == 6


def test_limits_do_not_store_addresses(copies):
    RateLimiter(copies[0]).check("login:203.0.113.9", 10)
    with copies[0].session() as session:
        assert "203.0.113.9" not in session.scalar(select(RateLimit)).caller


def test_database_clock_moves_and_is_current(copies):
    import time

    limiter = RateLimiter(copies[0])
    limiter.check("caller", 10)
    with copies[0].session() as session:
        assert abs(session.scalar(select(RateLimit)).spent_until - time.time() - 6) < 60


def test_one_copy_leads_until_it_stops_renewing(copies):
    clock = Clock()
    first, second = (Leadership(database, "jobs", 45, clock) for database in copies)
    assert first.acquire() and not second.acquire()
    clock.now += 40
    assert first.acquire()
    clock.now += 40
    assert not second.acquire()
    clock.now += 5
    assert second.acquire() and not first.acquire()


def test_a_copy_that_stops_hands_over_at_once(copies):
    clock = Clock()
    first, second = (Leadership(database, "jobs", 45, clock) for database in copies)
    assert first.acquire()
    second.release()
    assert not second.acquire()
    first.release()
    assert second.acquire()


def test_copies_competing_for_a_free_lease_elect_one(copies):
    candidates = [Leadership(copies[i % 2], "jobs", 45, Clock()) for i in range(8)]
    start, elected = threading.Barrier(8), []

    def compete(candidate):
        start.wait()
        if candidate.acquire():
            elected.append(candidate)

    threads = [threading.Thread(target=compete, args=(candidate,)) for candidate in candidates]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert len(elected) == 1
