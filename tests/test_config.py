import pytest
from pydantic import ValidationError

from reeve.config import Settings, check_secret_key, ensure_secret_key

NEW = "new-synthetic-secret-key-value-000000"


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
