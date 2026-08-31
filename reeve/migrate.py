"""Explicit migration entrypoint for deployment jobs and operators."""

from reeve.config import Settings
from reeve.db import Database

if __name__ == "__main__":
    Database(Settings().database_url).migrate()
