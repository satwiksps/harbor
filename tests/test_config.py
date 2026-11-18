import pytest
from pydantic import ValidationError

from reeve.app import renew_credentials
from reeve.config import Settings, check_secret_key, ensure_secret_key
from reeve.db import Database
from reeve.gateway import credential_owner
from reeve.models import Upstream
from reeve.vault import Vault

OLD, NEW = "old-synthetic-secret-key-value-000000", "new-synthetic-secret-key-value-000000"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for name in ("DATABASE_URL", "PORT", "GEMINI_API_KEY", "REEVE_SECRET_KEY", "REEVE_PUBLIC_URL"):
        monkeypatch.delenv(name, raising=False)


def test_public_address_decides_every_derived_value(monkeypatch):
    monkeypatch.setenv("REEVE_PUBLIC_URL", "https://reeve.example.com/")
    settings = Settings()
    assert settings.public_url == "https://reeve.example.com"
    assert settings.gateway_url == "https://reeve.example.com/mcp"
    assert settings.secure
    assert not Settings(public_url="http://localhost:8080").secure


@pytest.mark.parametrize("value", ["reeve.example.com", "ftp://example.com", "https://x.test/app", ""])
def test_unusable_public_addresses_are_rejected(value):
    with pytest.raises(ValidationError, match="REEVE_PUBLIC_URL"):
        Settings(public_url=value)


def test_hosting_platform_variables_work_unchanged(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgres://user:pass@db.example.com:5432/app")
    monkeypatch.setenv("PORT", "10000")
    settings = Settings()
    assert settings.database_url == "postgresql+psycopg://user:pass@db.example.com:5432/app"
    assert settings.port == 10000
    assert settings.internal_gateway_url == "http://127.0.0.1:10000/mcp"


def test_secret_key_is_created_once_and_reused(tmp_path):
    first = Settings(data_dir=str(tmp_path / "data"))
    ensure_secret_key(first)
    check_secret_key(first)
    second = Settings(data_dir=str(tmp_path / "data"))
    ensure_secret_key(second)
    assert first.secret_key == second.secret_key


def test_configured_secret_key_is_never_written_to_disk(tmp_path):
    settings = Settings(data_dir=str(tmp_path), secret_key=NEW)
    ensure_secret_key(settings)
    assert settings.secret_key == NEW and list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("value", ["", "too-short"])
def test_missing_or_weak_secret_key_stops_startup(value):
    settings = Settings(secret_key=value)
    ensure_secret_key(settings)
    with pytest.raises(RuntimeError, match="REEVE_SECRET_KEY"):
        check_secret_key(settings)


def test_changing_the_secret_key_renews_readable_credentials(caplog):
    database = Database("sqlite:///:memory:")
    database.migrate(testing=True)
    with database.session() as session:
        for slug, key in (("kept", OLD), ("lost", "an-unknown-synthetic-secret-key-000000")):
            session.add(
                Upstream(
                    id=slug,
                    name=slug,
                    slug=slug,
                    url="https://store.example.com/mcp",
                    credential=Vault(key).seal("token", credential_owner(slug)),
                )
            )
    settings = Settings(secret_key=NEW, previous_secret_keys=f"{OLD}, ")
    renew_credentials(database, Vault(settings.secret_key, settings.retired_secret_keys))
    with database.session() as session:
        kept = session.get(Upstream, "kept").credential
        lost = session.get(Upstream, "lost").credential
    assert Vault(NEW).open(kept, credential_owner("kept")) == "token"
    assert not Vault(NEW).is_current(lost)
    assert "secret of lost" in caplog.text and "token" not in caplog.text


@pytest.mark.parametrize(
    ("values", "offered"),
    [
        ({"public_url": "https://reeve.example.com"}, True),
        ({"public_url": "http://localhost:8080"}, True),
        ({"public_url": "http://192.168.1.5:8080"}, False),
        ({"public_url": "https://reeve.example.com", "app_sign_in": False}, False),
    ],
)
def test_signing_in_needs_a_safe_connection(values, offered):
    assert Settings(**values).offers_app_sign_in is offered
