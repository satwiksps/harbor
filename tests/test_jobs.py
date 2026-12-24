import asyncio
from types import SimpleNamespace

import pytest

from reeve import jobs
from reeve.db import Database
from reeve.jobs import BackgroundJobs

SETTINGS = SimpleNamespace(health_interval_seconds=0.02, activity_retention_days=90)


class Lease:
    def __init__(self, leads=True):
        self.leads, self.released = leads, False

    def acquire(self):
        if isinstance(self.leads, Exception):
            raise self.leads
        return self.leads

    def release(self):
        self.released = True


class Gateway:
    def __init__(self, fail=False):
        self.checks, self.fail = 0, fail

    async def refresh_all(self):
        self.checks += 1
        if self.fail:
            raise RuntimeError("private detail")


@pytest.fixture(autouse=True)
def quick_renewal(monkeypatch):
    monkeypatch.setattr(jobs, "RENEW_SECONDS", 0.02)


@pytest.fixture
def db():
    database = Database("sqlite:///:memory:")
    database.migrate(testing=True)
    return database


async def eventually(condition):
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0.01)


async def stop(task):
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def test_only_the_leader_works_and_another_copy_takes_over(db):
    busy, waiting = Lease(), Lease(leads=False)
    first, second = Gateway(), Gateway()
    leader = asyncio.create_task(BackgroundJobs(db, first, SETTINGS, busy).run())
    standby = asyncio.create_task(BackgroundJobs(db, second, SETTINGS, waiting).run())
    await eventually(lambda: first.checks >= 3)
    assert second.checks == 0
    await stop(leader)
    assert busy.released
    waiting.leads = True
    await eventually(lambda: second.checks >= 1)
    await stop(standby)


async def test_losing_the_lease_or_the_database_pauses_work(db):
    lease, gateway = Lease(), Gateway()
    task = asyncio.create_task(BackgroundJobs(db, gateway, SETTINGS, lease).run())
    await eventually(lambda: gateway.checks >= 1)
    lease.leads = ConnectionError("database is gone")
    await asyncio.sleep(0.15)
    paused_at = gateway.checks
    await asyncio.sleep(0.15)
    assert gateway.checks == paused_at
    lease.leads = True
    await eventually(lambda: gateway.checks > paused_at)
    await stop(task)


async def test_a_failing_job_runs_again_without_logging_details(db, caplog):
    gateway = Gateway(fail=True)
    task = asyncio.create_task(BackgroundJobs(db, gateway, SETTINGS, Lease()).run())
    await eventually(lambda: gateway.checks >= 3)
    await stop(task)
    assert "refresh_all failed (RuntimeError)" in caplog.text
    assert "private detail" not in caplog.text


async def test_standby_does_not_give_away_someone_elses_lease(db):
    lease = Lease(leads=False)
    task = asyncio.create_task(BackgroundJobs(db, Gateway(), SETTINGS, lease).run())
    await asyncio.sleep(0.05)
    await stop(task)
    assert not lease.released
