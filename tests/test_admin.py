from datetime import timedelta

from reeve.admin import main
from reeve.db import Database
from reeve.models import LoginSession, User, now
from reeve.security import check_password, hash_password


def database():
    db = Database("sqlite:///:memory:")
    db.migrate(testing=True)
    with db.session() as session:
        for name in ("asha", "ravi"):
            session.add(
                User(
                    id=name,
                    email=f"{name}@example.test",
                    name=name,
                    password_hash=hash_password("the-old-password"),
                )
            )
        session.flush()
        for name in ("asha", "ravi"):
            session.add(
                LoginSession(
                    id=name, token_hash=name, user_id=name, expires_at=now() + timedelta(hours=1)
                )
            )
    return db


def test_reset_password_replaces_it_and_signs_out_only_that_account(capsys):
    db = database()
    assert main(["reset-password", "Asha@Example.test"], db) == 0
    password = capsys.readouterr().out.splitlines()[0].rsplit(" ", 1)[1]
    with db.session() as session:
        asha = session.get(User, "asha")
        assert check_password(asha.password_hash, password)
        assert not check_password(asha.password_hash, "the-old-password")
        assert check_password(session.get(User, "ravi").password_hash, "the-old-password")
        assert session.get(LoginSession, "asha").revoked_at
        assert not session.get(LoginSession, "ravi").revoked_at


def test_unknown_account_is_reported(capsys):
    assert main(["reset-password", "nobody@example.test"], database()) == 1
    assert "No account uses nobody@example.test" in capsys.readouterr().err
