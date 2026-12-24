"""Work that belongs to the installation rather than to a request.

Every copy starts these jobs, and the one holding the lease does them. The others
wait, and one of them takes over within a minute if the leader disappears.
"""

import asyncio
import logging

from starlette.concurrency import run_in_threadpool

from reeve.cleanup import clean_up
from reeve.coordination import Leadership

logger = logging.getLogger(__name__)
console = logging.getLogger("uvicorn.error")
CLEANUP_INTERVAL = 3600
ALERT_INTERVAL = 3
# Missing two renewals in a row must not cost a healthy copy its lease.
LEASE_SECONDS, RENEW_SECONDS = 45, 15


class BackgroundJobs:
    def __init__(self, db, gateway, settings, leadership=None, alerts=None):
        self.db, self.gateway, self.settings, self.alerts = db, gateway, settings, alerts
        self.leadership = leadership or Leadership(db, "background-jobs", LEASE_SECONDS)
        self.leading = asyncio.Event()

    async def run(self):
        try:
            async with asyncio.TaskGroup() as group:
                group.create_task(self.keep_lease())
                group.create_task(
                    self.repeat(self.gateway.refresh_all, self.settings.health_interval_seconds)
                )
                group.create_task(self.repeat(self.clean_up, CLEANUP_INTERVAL))
                if self.alerts:
                    group.create_task(self.repeat(self.alerts.send_due, ALERT_INTERVAL))
        finally:
            if self.leading.is_set():
                try:
                    self.leadership.release()
                except Exception:
                    logger.warning("Could not hand over background jobs; the lease will run out")

    async def keep_lease(self):
        while True:
            try:
                leads = await run_in_threadpool(self.leadership.acquire)
            except Exception:
                # Without the database nobody can tell who leads, so do nothing.
                leads = False
            if leads and not self.leading.is_set():
                console.info("This copy now runs the background jobs")
            self.leading.set() if leads else self.leading.clear()
            await asyncio.sleep(RENEW_SECONDS)

    async def repeat(self, job, seconds):
        while True:
            await self.leading.wait()
            try:
                await job()
            except Exception as exc:
                logger.error("%s failed (%s) and will run again", job.__name__, type(exc).__name__)
            await asyncio.sleep(seconds)

    async def clean_up(self):
        removed = await run_in_threadpool(
            clean_up, self.db, self.settings.activity_retention_days
        )
        summary = ", ".join(f"{count} {kind}" for kind, count in removed.items() if count)
        if summary:
            console.info("Deleted old records: %s", summary)
