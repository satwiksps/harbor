"""State that every copy of Reeve must agree on, kept in the database they share.

Both parts use one atomic statement and the database's own clock, so copies on
machines with different clocks still agree.
"""

import hashlib
import math

from fastapi import HTTPException
from sqlalchemy import case, delete, func, literal_column, or_, select
from sqlalchemy.dialects import postgresql, sqlite

from reeve.models import Lease, RateLimit, uid


def database_clock(db):
    """The current time in seconds since 1970, as an SQL expression."""
    if db.engine.dialect.name == "postgresql":
        return func.extract("epoch", func.statement_timestamp())
    return literal_column("(julianday('now') - 2440587.5) * 86400.0")


def upsert(db, table):
    dialect = postgresql if db.engine.dialect.name == "postgresql" else sqlite
    return dialect.insert(table)


class RateLimiter:
    """Allow `limit` requests per window, then one more each time a share of it passes.

    One number per caller is enough: the moment at which it would have used up its
    allowance. Each request moves that moment forward, and a request that would push
    it more than one window ahead is refused without moving it.
    """

    def __init__(self, db, clock=None):
        self.db = db
        self.clock = clock or (lambda: database_clock(db))

    def check(self, key: str, limit: int, window: int = 60):
        table, moment, share = RateLimit.__table__, self.clock(), window / limit
        # Callers include network addresses. Only a hash is stored.
        caller = hashlib.sha256(key.encode()).hexdigest()
        spent_until = case((table.c.spent_until > moment, table.c.spent_until), else_=moment)
        # The small allowance absorbs rounding when requests share one timestamp.
        permitted = table.c.spent_until - moment <= window - share + 1e-6
        with self.db.engine.begin() as connection:
            accepted = connection.scalar(
                upsert(self.db, table)
                .values(caller=caller, spent_until=moment + share)
                .on_conflict_do_update(
                    index_elements=[table.c.caller],
                    set_={"spent_until": spent_until + share},
                    where=permitted,
                )
                .returning(table.c.caller)
            )
            if accepted:
                return
            wait = connection.scalar(
                select(table.c.spent_until - moment - (window - share)).where(
                    table.c.caller == caller
                )
            )
        raise HTTPException(
            429,
            "Too many requests. Retry shortly.",
            headers={"Retry-After": str(max(1, math.ceil(float(wait or 0) - 1e-6)))},
        )


class Leadership:
    """A lease that one copy holds at a time. It passes on when the holder stops renewing."""

    def __init__(self, db, name: str, seconds: float, clock=None):
        self.db, self.name, self.seconds = db, name, seconds
        self.holder = uid()
        self.clock = clock or (lambda: database_clock(db))

    def acquire(self) -> bool:
        """Take or renew the lease. False means another copy holds it."""
        table, moment = Lease.__table__, self.clock()
        values = {"holder": self.holder, "expires_at": moment + self.seconds}
        with self.db.engine.begin() as connection:
            return bool(
                connection.scalar(
                    upsert(self.db, table)
                    .values(name=self.name, **values)
                    .on_conflict_do_update(
                        index_elements=[table.c.name],
                        set_=values,
                        where=or_(table.c.holder == self.holder, table.c.expires_at <= moment),
                    )
                    .returning(table.c.holder)
                )
            )

    def release(self):
        """Let another copy take over at once instead of waiting for the lease to run out."""
        with self.db.engine.begin() as connection:
            connection.execute(
                delete(Lease).where(Lease.name == self.name, Lease.holder == self.holder)
            )
