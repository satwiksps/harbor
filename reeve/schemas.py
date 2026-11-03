import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

SLUG = r"^[a-z][a-z0-9-]{0,23}$"


class Model(BaseModel):
    model_config = {"extra": "forbid"}


def clean_email(value):
    value = value.strip().lower()
    local, separator, domain = value.partition("@")
    # Use the same ordinary ASCII mailbox form as the browser's email input.
    # Invalid invitations otherwise create accounts their owners cannot sign into.
    if (
        len(value) > 254
        or not separator
        or not 1 <= len(local) <= 64
        or local.startswith(".")
        or local.endswith(".")
        or ".." in local
        or not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+", local)
        or "." not in domain
        or any(
            not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in domain.split(".")
        )
    ):
        raise ValueError("Enter a valid email address")
    return value


def clean_name(value):
    if value is None:
        return value
    value = value.strip()
    if not value:
        raise ValueError("A name cannot be blank")
    return value


class LoginBody(Model):
    email: str
    password: str = Field(min_length=1, max_length=256)
    normalize_email = field_validator("email")(clean_email)


class PasswordBody(Model):
    current: str = Field(min_length=1, max_length=256)
    new: str = Field(min_length=12, max_length=256)


class AcceptInvite(Model):
    token: str = Field(max_length=128)
    name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=12, max_length=256)
    normalize_name = field_validator("name")(clean_name)


class SetupBody(Model):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=100)
    email: str
    password: str = Field(min_length=12, max_length=256)
    normalize_name = field_validator("name")(clean_name)
    normalize_email = field_validator("email")(clean_email)


class NewInvite(Model):
    email: str
    role: Literal["admin", "member"] = "member"
    normalize_email = field_validator("email")(clean_email)


class MemberUpdate(Model):
    role: Literal["admin", "member"] | None = None
    active: bool | None = None


class NewKey(Model):
    name: str = Field(min_length=1, max_length=100)
    user_id: str | None = None
    expires_in_days: int | None = Field(default=None, ge=1, le=365)
    read_only: bool = False
    normalize_name = field_validator("name")(clean_name)


class ServerBody(Model):
    name: str = Field(min_length=1, max_length=100)
    slug: str = Field(pattern=SLUG)
    url: str = Field(min_length=1, max_length=2048)
    auth_type: Literal["none", "bearer", "header"] = "none"
    credential: str | None = Field(default=None, max_length=8192)
    header_name: str | None = Field(default=None, max_length=100)
    enabled: bool = True
    normalize_name = field_validator("name")(clean_name)


class ServerUpdate(Model):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    url: str | None = Field(default=None, min_length=1, max_length=2048)
    auth_type: Literal["none", "bearer", "header"] | None = None
    credential: str | None = Field(default=None, max_length=8192)
    header_name: str | None = Field(default=None, max_length=100)
    enabled: bool | None = None
    clear_credential: bool = False
    normalize_name = field_validator("name")(clean_name)


def clean_store_address(value):
    """Accept what people copy from a browser, such as a wp-admin page."""
    value = (value or "").strip()
    if value and "://" not in value:
        value = "https://" + value
    return re.split(r"/wp-(?:admin|json|login)", value.split("?")[0].split("#")[0])[0].rstrip("/")


def clean_key(value, info):
    value = (value or "").strip()
    prefix = "ck_" if info.field_name == "consumer_key" else "cs_"
    # WooCommerce shows both side by side, so they are easy to swap or cut short.
    if value and not re.fullmatch(prefix + r"\S{8,}", value):
        raise ValueError(f"The {info.field_name.replace('_', ' ')} starts with {prefix}")
    return value or None


class StoreBody(Model):
    platform: Literal["woocommerce"] = "woocommerce"
    url: str = Field(min_length=1, max_length=2048)
    consumer_key: str = Field(min_length=1, max_length=200)
    consumer_secret: str = Field(min_length=1, max_length=200)
    # The store's own title, unless a name is given.
    name: str | None = Field(default=None, max_length=100)
    slug: str | None = Field(default=None, pattern=SLUG)
    team_can_read: bool = False
    normalize_url = field_validator("url")(clean_store_address)
    normalize_name = field_validator("name")(clean_name)
    normalize_keys = field_validator("consumer_key", "consumer_secret")(clean_key)


class StoreUpdate(Model):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    url: str | None = Field(default=None, min_length=1, max_length=2048)
    consumer_key: str | None = Field(default=None, max_length=200)
    consumer_secret: str | None = Field(default=None, max_length=200)
    enabled: bool | None = None
    normalize_url = field_validator("url")(clean_store_address)
    normalize_name = field_validator("name")(clean_name)
    normalize_keys = field_validator("consumer_key", "consumer_secret")(clean_key)

    @model_validator(mode="after")
    def keep_keys_together(self):
        if bool(self.consumer_key) != bool(self.consumer_secret):
            raise ValueError("Enter both the consumer key and the consumer secret")
        return self


class PermissionUpdate(Model):
    permissions: dict[str, Literal["read", "write"]]


class ChatMessage(Model):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=16000)


class ChatBody(Model):
    messages: list[ChatMessage] = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def cap_total(self):
        if sum(len(message.content) for message in self.messages) > 40000:
            raise ValueError("Conversation is too long; start a new chat")
        if self.messages[-1].role != "user":
            raise ValueError("The last message must be from the user")
        return self


class ConfirmBody(Model):
    id: str
    approve: bool
    version: str = Field(max_length=64)
