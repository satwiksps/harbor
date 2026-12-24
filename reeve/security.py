import base64
import hashlib
import hmac
import json
import secrets
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timedelta
from threading import BoundedSemaphore

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import HTTPException
from sqlalchemy import select

from reeve.models import ApiKey, AppToken, LoginSession, User, now

password_hasher = PasswordHasher()
# Argon2 uses 64 MiB per operation. Two slots leave headroom within the
# single gateway's 512 MiB limit; overload must not create an unbounded queue.
_password_slots = BoundedSemaphore(2)
# Recording every use would make one client's simultaneous calls wait for each other.
LAST_USED_PRECISION = timedelta(minutes=1)


@contextmanager
def password_slot():
    if not _password_slots.acquire(blocking=False):
        raise HTTPException(
            503, "Sign-in is busy. Please retry shortly.", headers={"Retry-After": "1"}
        )
    try:
        yield
    finally:
        _password_slots.release()


def hash_password(password: str) -> str:
    with password_slot():
        return password_hasher.hash(password)


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def random_token() -> str:
    return secrets.token_urlsafe(32)


def check_password(encoded: str, password: str) -> bool:
    with password_slot():
        try:
            return password_hasher.verify(encoded, password)
        except (VerificationError, InvalidHashError):
            return False


# The name of the built-in assistant in Activity and approvals.
CHAT = "Reeve chat"


@dataclass(frozen=True)
class Principal:
    id: str
    email: str
    name: str
    role: str
    session_id: str | None = None
    key_id: str | None = None
    # The key or app may only look things up.
    read_only: bool = False
    # What the person used, as Activity names it.
    client: str | None = None


def csrf(secret: str, session_id: str) -> str:
    return hmac.new(secret.encode(), ("csrf:" + session_id).encode(), hashlib.sha256).hexdigest()


def delegate(secret: str, session_id: str) -> str:
    payload = (
        base64.urlsafe_b64encode(
            json.dumps(
                {"sid": session_id, "exp": int(time.time()) + 300, "aud": "chat-gateway"},
                separators=(",", ":"),
            ).encode()
        )
        .decode()
        .rstrip("=")
    )
    signature = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"chat.{payload}.{signature}"


def delegation_session(secret: str, token: str) -> str:
    try:
        _, payload, signature = token.split(".")
        expected = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError()
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        if data["aud"] != "chat-gateway" or data["exp"] <= time.time():
            raise ValueError()
        return data["sid"]
    except (ValueError, KeyError, TypeError):
        raise HTTPException(401, "Invalid or expired chat credential") from None


def has_expired(key: ApiKey) -> bool:
    return key.expires_at is not None and key.expires_at <= now()


# Marks tokens of signed-in apps. Personal keys begin with "reeve_", so none looks like this.
ACCESS_TOKEN = "reeveapp_"


def find_key(session, bearer: str, audience: str | None = None) -> ApiKey | None:
    """The key or app behind a bearer credential, whether or not it still works.

    With an audience, an app's token has to be current and issued for that address.
    """
    if not bearer.startswith(ACCESS_TOKEN):
        return session.scalar(
            select(ApiKey).where(ApiKey.token_hash == digest(bearer), ApiKey.kind == "key")
        )
    row = session.execute(
        select(ApiKey, AppToken.expires_at)
        .join(AppToken, AppToken.key_id == ApiKey.id)
        .where(AppToken.token_hash == digest(bearer), AppToken.kind == "access")
    ).one_or_none()
    if not row or (audience and (row.expires_at <= now() or row.ApiKey.audience != audience)):
        return None
    return row.ApiKey


def authenticate(db, settings, *, cookie=None, bearer=None) -> Principal:
    with db.session() as session:
        login = None
        key = None
        if bearer:
            if bearer.startswith("chat."):
                login = session.get(
                    LoginSession, delegation_session(settings.secret_key, bearer)
                )
            else:
                key = find_key(session, bearer, settings.gateway_url)
                if not key or key.revoked_at:
                    raise HTTPException(
                        401,
                        "Sign in again to continue"
                        if bearer.startswith(ACCESS_TOKEN)
                        else "Invalid or revoked API key",
                    )
                if has_expired(key):
                    raise HTTPException(401, "This API key has expired. Create a new one in Reeve.")
        elif cookie:
            login = session.scalar(
                select(LoginSession).where(LoginSession.token_hash == digest(cookie))
            )
        else:
            raise HTTPException(401, "Sign in or supply a gateway API key")
        if not key and (not login or login.revoked_at or login.expires_at <= now()):
            raise HTTPException(401, "Session expired or revoked")
        user = session.get(User, key.user_id if key else login.user_id)
        if not user or not user.active:
            raise HTTPException(401, "Account is inactive")
        if key and (
            not key.last_used_at or now() - key.last_used_at > LAST_USED_PRECISION
        ):
            key.last_used_at = now()
        return Principal(
            user.id,
            user.email,
            user.name,
            user.role,
            login.id if login else None,
            key.id if key else None,
            bool(key and key.read_only),
            key.name if key else CHAT if bearer else None,
        )


def refresh_principal(db, principal):
    """Recheck queued calls immediately before execution, after any revocation or role edit."""
    read_only = False
    with db.session() as session:
        if principal.key_id:
            key = session.get(ApiKey, principal.key_id)
            if not key or key.user_id != principal.id or key.revoked_at:
                raise HTTPException(401, "API key was revoked while the call was waiting")
            if has_expired(key):
                raise HTTPException(401, "API key expired while the call was waiting")
            read_only = key.read_only
        elif principal.session_id:
            login = session.get(LoginSession, principal.session_id)
            if (
                not login
                or login.user_id != principal.id
                or login.revoked_at
                or login.expires_at <= now()
            ):
                raise HTTPException(
                    401, "Session expired or was revoked while the call was waiting"
                )
        else:
            raise HTTPException(401, "An authenticated session or API key is required")
        user = session.get(User, principal.id)
        if not user or not user.active:
            raise HTTPException(401, "Account is inactive")
        return Principal(
            user.id,
            user.email,
            user.name,
            user.role,
            principal.session_id,
            principal.key_id,
            read_only,
        )
