"""Alerts are saved with the approval, sent once, and tried again when that fails."""

import asyncio
import hashlib
import hmac
import json
import smtplib
from contextlib import asynccontextmanager
from datetime import timedelta
from types import SimpleNamespace

import httpcore2
import httpx2
import pytest
from sqlalchemy import select

from reeve.alerts import RETRIES, AlertError, Alerts, channel_owner, slack_message
from reeve.db import Database
from reeve.models import Alert, AlertChannel, Approval, User, now
from reeve.vault import Vault

VAULT = Vault("synthetic-secret-key-for-alert-tests-only")
SETTINGS = SimpleNamespace(
    public_url="https://reeve.example.com",
    smtp_url="smtp://reeve%40example.com:p%2Fw@mail.example.com:587",
    email_from="reeve@example.com",
)


class Receiver:
    def __init__(self, *answers):
        self.answers, self.requests = list(answers), []

    async def __call__(self, request):
        self.requests.append(request)
        answer = self.answers.pop(0) if self.answers else 200
        if isinstance(answer, Exception):
            raise answer
        return httpx2.Response(answer)

    @asynccontextmanager
    async def client(self):
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(self)) as http:
            yield http


@pytest.fixture
def db():
    database = Database("sqlite:///:memory:")
    database.migrate(testing=True)
    with database.session() as session:
        session.add(User(id="asha", email="a@example.com", name="Asha", password_hash="x"))
    yield database
    database.engine.dispose()


def add_channel(db, kind="webhook", name="Ops", enabled=True, **target):
    target = target or {"url": "https://hooks.example.com/T1/secret-path", "secret": "shared"}
    with db.session() as session:
        session.add(
            AlertChannel(
                id=name,
                kind=kind,
                name=name,
                enabled=enabled,
                target=VAULT.seal(json.dumps(target), channel_owner(name)),
            )
        )


def ask(db, alerts, name="request", **values):
    with db.session() as session:
        approval = Approval(
            **{
                "id": name,
                "user_id": "asha",
                "user_name": "Asha",
                "client": "Claude",
                "server_id": "shop",
                "server_name": "Tea & Co",
                "tool": "add_order_note",
                "public_name": "tea__add_order_note",
                "target_hash": "x",
                "arguments": {"note": "Call Meera on 080"},
                "title": "Add a note to order 1042",
                "changes": [{"label": "Note", "from": None, "to": "Call Meera on 080"}],
                "notes": [],
                "rules": ["Notes"],
                "expires_at": now() + timedelta(hours=1),
                **values,
            }
        )
        session.add(approval)
        session.flush()
        alerts.queue(session, approval)


def queued(db):
    with db.session() as session:
        return session.scalars(select(Alert)).all()


def channel(db, name="Ops"):
    with db.session() as session:
        return session.get(AlertChannel, name)


async def test_a_webhook_gets_a_signed_message_without_customer_details(db):
    receiver = Receiver()
    alerts = Alerts(db, SETTINGS, VAULT, receiver.client)
    add_channel(db)
    add_channel(db, name="Paused", enabled=False)
    ask(db, alerts)
    assert len(queued(db)) == 1
    await alerts.send_due()
    await alerts.send_due()
    (request,) = receiver.requests
    body = json.loads(request.content)
    assert body["event"] == "approval.waiting"
    assert body["approval"]["title"] == "Add a note to order 1042"
    assert body["approval"]["url"] == "https://reeve.example.com/#approvals/request"
    assert b"Meera" not in request.content and b"080" not in request.content
    moment, received = (
        part.split("=")[1] for part in request.headers["reeve-signature"].split(",")
    )
    expected = hmac.new(b"shared", f"{moment}.".encode() + request.content, hashlib.sha256)
    assert received == expected.hexdigest()
    assert queued(db) == [] and channel(db).last_sent_at and not channel(db).last_error


async def test_failures_are_tried_again_later_and_then_given_up(db):
    receiver = Receiver(*([500] * 10))
    alerts = Alerts(db, SETTINGS, VAULT, receiver.client)
    add_channel(db)
    ask(db, alerts)
    for attempt in range(1, len(RETRIES) + 2):
        await alerts.send_due()
        assert len(receiver.requests) == attempt
        assert channel(db).last_error == "The address answered with error 500"
        # Not due yet, so nothing is sent.
        await alerts.send_due()
        assert len(receiver.requests) == attempt
        with db.session() as session:
            for alert in session.scalars(select(Alert)):
                alert.due_at = now()
    assert queued(db) == []


async def test_recovery_clears_the_error(db):
    receiver = Receiver(httpcore2.ConnectError("hooks.example.com/T1/secret-path"), 200)
    alerts = Alerts(db, SETTINGS, VAULT, receiver.client)
    add_channel(db)
    ask(db, alerts)
    await alerts.send_due()
    assert channel(db).last_error == "Could not connect to the address"
    with db.session() as session:
        session.scalar(select(Alert)).due_at = now()
    await alerts.send_due()
    assert channel(db).last_error is None and queued(db) == []


async def test_nobody_hears_about_requests_that_are_already_decided(db):
    receiver = Receiver()
    alerts = Alerts(db, SETTINGS, VAULT, receiver.client)
    add_channel(db)
    ask(db, alerts, "decided")
    ask(db, alerts, "late", expires_at=now() - timedelta(seconds=1))
    with db.session() as session:
        session.get(Approval, "decided").status = "done"
    await alerts.send_due()
    assert receiver.requests == [] and queued(db) == []


async def test_one_broken_channel_does_not_hold_up_another(db):
    receiver = Receiver(404, 200)
    alerts = Alerts(db, SETTINGS, VAULT, receiver.client)
    add_channel(db, name="Broken")
    add_channel(db, name="Working")
    ask(db, alerts)
    await alerts.send_due()
    states = sorted(bool(channel(db, name).last_error) for name in ("Broken", "Working"))
    assert states == [False, True] and len(queued(db)) == 1


def test_slack_text_cannot_mention_everyone():
    item = {
        "title": "Publish <!channel> & more",
        "requested_by": "Asha",
        "client": "<https://bad.example|Claude>",
        "connection": "Tea & Co",
        "url": "https://reeve.example.com/#approvals/1",
    }
    message = json.dumps(slack_message(item))
    assert "<!channel>" not in message and "&lt;!channel&gt; &amp; more" in message
    assert "<https://bad" not in message


class FakeSmtp:
    offers_tls = True
    sent = []

    def __init__(self, host, port, timeout):
        self.log = [(host, port)]
        FakeSmtp.sent.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def ehlo(self):
        pass

    def has_extn(self, name):
        return name == "starttls" and self.offers_tls

    def starttls(self):
        self.log.append("tls")

    def login(self, user, password):
        self.log.append((user, password))

    def send_message(self, message):
        self.message = message


async def test_email_uses_encryption_and_one_line_subjects(db, monkeypatch):
    monkeypatch.setattr(smtplib, "SMTP", FakeSmtp)
    FakeSmtp.sent.clear()
    alerts = Alerts(db, SETTINGS, VAULT, Receiver().client)
    add_channel(db, kind="email", to="ops@example.com")
    ask(db, alerts, title="Publish Tea\nBcc: everyone@example.com")
    await alerts.send_due()
    (mail,) = FakeSmtp.sent
    assert mail.log == [("mail.example.com", 587), "tls", ("reeve@example.com", "p/w")]
    assert mail.message["To"] == "ops@example.com" and mail.message["Bcc"] is None
    assert mail.message["Subject"] == "Approval needed: Publish Tea Bcc: everyone@example.com"
    assert "https://reeve.example.com/#approvals/request" in mail.message.get_content()


async def test_a_mail_password_is_never_sent_in_the_clear(db, monkeypatch):
    monkeypatch.setattr(smtplib, "SMTP", FakeSmtp)
    monkeypatch.setattr(FakeSmtp, "offers_tls", False)
    alerts = Alerts(db, SETTINGS, VAULT, Receiver().client)
    add_channel(db, kind="email", to="ops@example.com")
    with pytest.raises(AlertError, match="no encryption"):
        await alerts.test(channel(db))


async def test_a_silent_address_does_not_block_the_queue(db, monkeypatch):
    monkeypatch.setattr("reeve.alerts.SECONDS_TO_SEND", 0.05)

    @asynccontextmanager
    async def slow():
        await asyncio.sleep(5)
        yield

    alerts = Alerts(db, SETTINGS, VAULT, slow)
    add_channel(db)
    with pytest.raises(AlertError, match="No answer"):
        await alerts.test(channel(db))
