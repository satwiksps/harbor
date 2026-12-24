import os
import secrets
import time
from functools import cached_property
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MINIMUM_SECRET_LENGTH = 32


class Settings(BaseSettings):
    """Configuration from environment variables.

    Names take a REEVE_ prefix, apart from the ones hosting platforms and
    providers already define: DATABASE_URL, PORT and GEMINI_API_KEY.
    """

    model_config = SettingsConfigDict(
        env_prefix="REEVE_", env_file=None, extra="ignore", populate_by_name=True
    )
    # The address people and MCP clients use. Links, cookies, accepted origins and
    # the MCP endpoint all follow from it.
    public_url: str = "http://localhost:8080"
    database_url: str = Field(
        default="postgresql+psycopg://reeve@localhost/reeve",
        validation_alias=AliasChoices("REEVE_DATABASE_URL", "DATABASE_URL"),
    )
    port: int = Field(
        default=8080, ge=1, le=65535, validation_alias=AliasChoices("REEVE_PORT", "PORT")
    )
    # Signs sessions and encrypts stored credentials. When it is empty, Reeve creates
    # one in data_dir on first start.
    secret_key: str = ""
    previous_secret_keys: str = ""
    data_dir: str = ""
    # Addresses of reverse proxies whose X-Forwarded-For header can be believed.
    trusted_proxies: str = "127.0.0.1"
    allowed_internal_hosts: str = ""
    # Optional unattended setup. Without these, the first visitor with the setup
    # code from the log creates the administrator in the browser.
    admin_email: str = ""
    admin_password: str = ""
    admin_name: str = "Administrator"
    initial_connections: str = "[]"
    store_url: str = ""
    console_dir: str = ""
    internal_url: str = ""
    gemini_api_key: str = Field(default="", validation_alias=AliasChoices("GEMINI_API_KEY"))
    gemini_model: str = Field(
        default="gemini-3.1-flash-lite", validation_alias=AliasChoices("GEMINI_MODEL")
    )
    gemini_request_timeout_seconds: float = Field(default=45, ge=5, le=90)
    chat_timeout_seconds: float = Field(default=120, ge=30, le=180)
    # Stores on shared hosting can take several seconds for each request.
    tool_timeout_seconds: float = Field(default=30, ge=1, le=120)
    discovery_timeout_seconds: float = 8
    health_interval_seconds: float = 15
    session_hours: int = 12
    # Lets AI clients connect by signing in, next to personal API keys.
    app_sign_in: bool = True
    # For approval alerts by email, such as smtp://user:password@mail.example.com:587.
    smtp_url: str = ""
    email_from: str = ""
    # How long a request waits for a person before it is dropped.
    approval_hours: int = Field(default=24, ge=1, le=720)
    # How long Activity goes back. Zero keeps everything.
    activity_retention_days: int = Field(default=90, ge=0, le=3650)
    testing: bool = False

    @field_validator("public_url")
    @classmethod
    def check_public_url(cls, value):
        value = value.strip().rstrip("/")
        parts = urlsplit(value)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.path:
            raise ValueError("REEVE_PUBLIC_URL must be an address such as https://reeve.example.com")
        return value

    @field_validator("database_url")
    @classmethod
    def use_installed_driver(cls, value):
        # Hosting platforms hand out postgres:// URLs, which SQLAlchemy no longer reads.
        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+psycopg://" + value.removeprefix(prefix)
        return value

    @property
    def gateway_url(self) -> str:
        return f"{self.public_url}/mcp"

    @property
    def internal_gateway_url(self) -> str:
        return f"{self.internal_url.rstrip('/') or f'http://127.0.0.1:{self.port}'}/mcp"

    @property
    def offers_app_sign_in(self) -> bool:
        """Signing in needs HTTPS. A computer talking to itself is the only exception."""
        local = urlsplit(self.public_url).hostname in {"localhost", "127.0.0.1", "::1"}
        return self.app_sign_in and (self.secure or local)

    @property
    def secure(self) -> bool:
        return self.public_url.startswith("https://")

    @cached_property
    def internal_hosts(self) -> set[str]:
        return {x.strip().lower() for x in self.allowed_internal_hosts.split(",") if x.strip()}

    @property
    def retired_secret_keys(self) -> tuple[str, ...]:
        return tuple(x.strip() for x in self.previous_secret_keys.split(",") if x.strip())


def ensure_secret_key(settings: Settings) -> None:
    """Load the generated key, or create it once, when none was configured."""
    if settings.secret_key or not settings.data_dir:
        return
    path = Path(settings.data_dir) / "secret-key"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Exclusive creation keeps the first key if two copies start together.
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    except OSError as exc:
        raise RuntimeError(f"Reeve cannot write to its data directory {path.parent}") from exc
    else:
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            file.write(secrets.token_urlsafe(48))
    for _ in range(20):
        # Another copy may have created the file and not finished writing it.
        settings.secret_key = path.read_text(encoding="utf-8").strip()
        if settings.secret_key:
            return
        time.sleep(0.1)


def check_secret_key(settings: Settings) -> None:
    if len(settings.secret_key) < MINIMUM_SECRET_LENGTH:
        raise RuntimeError(
            f"Set REEVE_SECRET_KEY to at least {MINIMUM_SECRET_LENGTH} random characters, "
            "or set REEVE_DATA_DIR to a persistent directory so Reeve can create one."
        )
