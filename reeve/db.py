import logging
import time
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from reeve.models import Base

logger = logging.getLogger("uvicorn.error")
# Any fixed number works, as long as every copy of Reeve uses the same one.
STARTUP_LOCK = 7_233_833
# The server answered, so waiting longer cannot help.
PERMANENT_CONNECTION_ERRORS = ("authentication failed", "does not exist", "no pg_hba.conf entry")


class Database:
    def __init__(self, url: str):
        options = {"pool_pre_ping": True}
        parsed = make_url(url)
        if parsed.get_backend_name() == "postgresql":
            # Bound failed connects, pool starvation and lock contention. Preserve
            # options such as a caller's search_path while enforcing request limits.
            configured_options = parsed.query.get("options", "")
            options.update(
                pool_timeout=5,
                connect_args={
                    "connect_timeout": 5,
                    "options": (
                        f"{configured_options} -c statement_timeout=15000 -c lock_timeout=5000"
                    ).strip(),
                    "keepalives": 1,
                    "keepalives_idle": 10,
                    "keepalives_interval": 5,
                    "keepalives_count": 2,
                    "tcp_user_timeout": 10000,
                },
            )
        if url.startswith("sqlite"):
            options["connect_args"] = {"check_same_thread": False}
            if ":memory:" in url:
                options["poolclass"] = StaticPool
        self.engine = create_engine(url, **options)
        self.factory = sessionmaker(self.engine, expire_on_commit=False)

    @contextmanager
    def session(self):
        with self.factory() as session:
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise

    def _take_turns(self, connection):
        """Copies that start together wait here; later ones find nothing left to do."""
        if self.engine.dialect.name == "postgresql":
            connection.execute(text("SET LOCAL lock_timeout = 0"))
            connection.execute(text("SET LOCAL statement_timeout = 0"))
            connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": STARTUP_LOCK})

    @contextmanager
    def startup_session(self):
        """A session that only one starting copy can hold."""
        with self.session() as session:
            self._take_turns(session)
            yield session

    def wait_until_ready(self, timeout=60.0):
        """Give a database that starts alongside Reeve time to accept connections."""
        deadline, delay = time.monotonic() + timeout, 0.5
        waiting = False
        while True:
            try:
                with self.engine.connect() as connection:
                    connection.execute(text("SELECT 1"))
                if waiting:
                    logger.info("Database is ready")
                return
            except OperationalError as exc:
                if any(message in str(exc.orig) for message in PERMANENT_CONNECTION_ERRORS):
                    raise
                if time.monotonic() + delay >= deadline:
                    logger.error("Database did not accept connections within %d seconds", timeout)
                    raise
                if not waiting:
                    logger.info("Waiting for the database to accept connections")
                    waiting = True
                time.sleep(delay)
                delay = min(delay * 2, 5)

    def migrate(self, testing=False):
        if testing:
            Base.metadata.create_all(self.engine)
            return
        from alembic import command
        from alembic.config import Config

        config = Config()
        config.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
        with self.engine.begin() as connection:
            self._take_turns(connection)
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
