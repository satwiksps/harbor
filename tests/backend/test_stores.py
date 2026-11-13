"""Stores from the API to the AI client, with the store itself replaced."""
# ruff: noqa: F811

import asyncio

import pytest
from sqlalchemy import select

from reeve.models import Lease
from reeve.stores import StoreError, one_at_a_time
from tests.backend.test_backend import environment, member_client, use_client  # noqa: F401
from tests.backend.test_chat_resilience import answer, ask, provider_wire  # noqa: F401


async def test_the_lease_is_shared_and_only_kept_when_the_result_is_unknown(environment):
    db = environment[0].state.db

    def leases():
        with db.session() as session:
            return len(session.scalars(select(Lease)).all())

    async with one_at_a_time(db, "refund:1", 60):
        async with one_at_a_time(db, "refund:2", 60):
            assert leases() == 2
        with pytest.raises(StoreError, match="still running"):
            async with one_at_a_time(db, "refund:1", 60):
                pytest.fail("Two copies changed the same order at once")
    assert leases() == 0
    with pytest.raises(StoreError):
        async with one_at_a_time(db, "refund:1", 60):
            raise StoreError("Refused")
    assert leases() == 0
    for problem in (StoreError("Lost", uncertain=True), TimeoutError(), asyncio.CancelledError()):
        with pytest.raises(type(problem)):
            async with one_at_a_time(db, type(problem).__name__, 60):
                raise problem
    assert leases() == 3
