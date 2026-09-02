"""Explicit migration entrypoint for deployment jobs and operators."""

from reeve.config import Settings
from reeve.db import Database

if __name__ == "__main__":
    database = Database(Settings().database_url)
    database.wait_until_ready()
    database.migrate()
