"""Account recovery for whoever operates the server.

    docker compose exec reeve python -m reeve.admin reset-password you@example.com
"""

import argparse
import secrets
import sys

from sqlalchemy import select, update

from reeve.config import Settings
from reeve.db import Database
from reeve.models import LoginSession, User, now
from reeve.security import hash_password


def reset_password(db, email: str) -> str | None:
    """Set a new random password and end the account's browser sessions."""
    password = secrets.token_urlsafe(15)
    with db.session() as session:
        user = session.scalar(select(User).where(User.email == email.strip().lower()))
        if not user:
            return None
        user.password_hash = hash_password(password)
        session.execute(
            update(LoginSession)
            .where(LoginSession.user_id == user.id, LoginSession.revoked_at.is_(None))
            .values(revoked_at=now())
        )
    return password


def main(arguments=None, db=None):
    parser = argparse.ArgumentParser(prog="python -m reeve.admin")
    commands = parser.add_subparsers(dest="command", required=True)
    reset = commands.add_parser("reset-password", help="set a new random password")
    reset.add_argument("email")
    options = parser.parse_args(arguments)
    password = reset_password(db or Database(Settings().database_url), options.email)
    if password is None:
        print(f"No account uses {options.email}.", file=sys.stderr)
        return 1
    print(f"New password for {options.email}: {password}")
    print("Browser sessions for this account were signed out. Personal keys still work.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
