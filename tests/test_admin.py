import io
from datetime import timedelta
from types import SimpleNamespace

import pytest

from reeve import admin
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
    assert main(["reset-password", "Asha@Example.test"], db, lambda: "a-brand-new-password") == 0
    assert "a-brand-new-password" not in capsys.readouterr().out
    with db.session() as session:
        asha = session.get(User, "asha")
        assert check_password(asha.password_hash, "a-brand-new-password")
        assert not check_password(asha.password_hash, "the-old-password")
        assert check_password(session.get(User, "ravi").password_hash, "the-old-password")
        assert session.get(LoginSession, "asha").revoked_at
        assert not session.get(LoginSession, "ravi").revoked_at


@pytest.mark.parametrize(
    "entered, problem", [("too-short", "at least 12"), ("", "at least 12"), (None, "different")]
)
def test_unusable_entry_changes_nothing(capsys, entered, problem):
    db = database()
    assert main(["reset-password", "asha@example.test"], db, lambda: entered) == 1
    assert problem in capsys.readouterr().err
    with db.session() as session:
        assert check_password(session.get(User, "asha").password_hash, "the-old-password")
        assert not session.get(LoginSession, "asha").revoked_at


def test_unknown_account_is_reported_before_asking_for_a_password(capsys):
    def never():
        raise AssertionError("No password is needed for an unknown account")

    assert main(["reset-password", "nobody@example.test"], database(), never) == 1
    assert "No account uses nobody@example.test" in capsys.readouterr().err


@pytest.mark.parametrize("answers, expected", [(["one", "one"], "one"), (["one", "two"], None)])
def test_terminal_entry_is_asked_twice(monkeypatch, answers, expected):
    monkeypatch.setattr(admin.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr(admin, "getpass", lambda prompt: answers.pop(0))
    assert admin.read_new_password() == expected


def test_piped_entry_reads_one_line(monkeypatch):
    monkeypatch.setattr(admin.sys, "stdin", io.StringIO("from-a-script\r\nignored\n"))
    assert admin.read_new_password() == "from-a-script"
