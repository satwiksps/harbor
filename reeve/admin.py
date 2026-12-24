"""Account recovery for whoever operates the server.

    docker compose exec reeve python -m reeve.admin reset-password you@example.com
"""

import argparse
import sys
from getpass import getpass

from sqlalchemy import select, update

from reeve.config import Settings
from reeve.db import Database
from reeve.models import LoginSession, User, now
from reeve.security import hash_password

MINIMUM_LENGTH = 12


def read_new_password() -> str | None:
    """Ask twice without showing it, or read one line when input is piped in."""
    if not sys.stdin.isatty():
        return sys.stdin.readline().rstrip("\r\n")
    entered = getpass("New password: ")
    return entered if entered == getpass("Repeat it: ") else None


def recover_account(db, email: str, read=read_new_password) -> str | None:
    """Replace the password and end the account's browser sessions. Returns any problem."""
    with db.session() as session:
        user = session.scalar(select(User).where(User.email == email.strip().lower()))
        if not user:
            return f"No account uses {email}."
        entered = read()
        if entered is None:
            return "Those two entries are different. Nothing was changed."
        if len(entered) < MINIMUM_LENGTH:
            return f"Use at least {MINIMUM_LENGTH} characters. Nothing was changed."
        user.password_hash = hash_password(entered)
        session.execute(
            update(LoginSession)
            .where(LoginSession.user_id == user.id, LoginSession.revoked_at.is_(None))
            .values(revoked_at=now())
        )
    return None


def main(arguments=None, db=None, read=read_new_password):
    parser = argparse.ArgumentParser(prog="python -m reeve.admin")
    commands = parser.add_subparsers(dest="command", required=True)
    reset = commands.add_parser("reset-password", help="choose a new password for an account")
    reset.add_argument("email")
    options = parser.parse_args(arguments)
    problem = recover_account(db or Database(Settings().database_url), options.email, read)
    if problem:
        print(problem, file=sys.stderr)
        return 1
    print(f"Changed the password for {options.email} and signed it out of every browser.")
    print("Personal keys still work. Revoke them in the console if they may have leaked.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
