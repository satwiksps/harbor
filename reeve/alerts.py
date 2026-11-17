"""Tell people outside the console that a request waits for them.

A message is saved together with the approval it is about and sent by the copy that runs
the background jobs. It survives a restart, and a failed one is tried again.
"""

import asyncio
import hashlib
import hmac
import json
import logging
import smtplib
import time
from datetime import timedelta
from email.message import EmailMessage
from urllib.parse import unquote, urlsplit

import httpcore2
import httpx2
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from reeve.approvals import current_status
from reeve.models import Alert, AlertChannel, Approval, now

logger = logging.getLogger(__name__)
# Waits before each new attempt. After the last one the message is dropped.
RETRIES = (timedelta(seconds=10), timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=30))
SECONDS_TO_SEND = 15


class AlertError(Exception):
    """Why a message could not be sent, in words that are safe to show."""


def channel_owner(channel_id: str) -> str:
    return f"alert:{channel_id}"


def describe(approval: Approval, public_url: str) -> dict:
    """What leaves Reeve. Arguments and notes stay inside, as they can name customers."""
    return {
        "id": approval.id,
        "title": approval.title,
        "requested_by": approval.user_name,
        "client": approval.client,
        "connection": approval.server_name,
        "tool": approval.tool,
        "rules": approval.rules,
        "expires_at": approval.expires_at.isoformat() + "Z",
        "url": f"{public_url}/#approvals/{approval.id}",
    }


def example(public_url: str) -> dict:
    return {
        "id": "test",
        "title": "This is a test. Nothing waits for you.",
        "requested_by": "Reeve",
        "client": "Reeve",
        "connection": "Reeve",
        "tool": "test",
        "rules": [],
        "expires_at": now().isoformat() + "Z",
        "url": f"{public_url}/#approvals",
    }


def slack_message(item: dict) -> dict:
    def plain(text: str) -> str:
        # Slack reads these three as markup, for example <!channel>.
        return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    text = (
        f"*{plain(item['title'])}*\n"
        f"{plain(item['requested_by'])} asked for this through {plain(item['client'])} on "
        f"{plain(item['connection'])}."
    )
    return {
        "text": f"Approval needed: {plain(item['title'])}",
        "blocks": [
            {"type": "section", "text": {"type": "mrkdwn", "text": text}},
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Review in Reeve"},
                        "url": item["url"],
                    }
                ],
            },
        ],
    }


def signature(secret: str, moment: int, body: bytes) -> str:
    """Lets the receiver check that a message came from Reeve and is recent."""
    digest = hmac.new(secret.encode(), f"{moment}.".encode() + body, hashlib.sha256)
    return f"t={moment},v1={digest.hexdigest()}"


class Alerts:
    def __init__(self, db, settings, vault, http_client):
        self.db, self.settings, self.vault = db, settings, vault
        self.http_client = http_client

    def queue(self, session, approval: Approval):
        channels = session.scalars(select(AlertChannel.id).where(AlertChannel.enabled.is_(True)))
        for channel_id in channels.all():
            session.add(Alert(channel_id=channel_id, approval_id=approval.id))

    async def send_due(self):
        for alert_id in await run_in_threadpool(self._due):
            await self._send_one(alert_id)

    def _due(self) -> list[str]:
        with self.db.session() as session:
            return list(
                session.scalars(
                    select(Alert.id).where(Alert.due_at <= now()).order_by(Alert.due_at).limit(20)
                )
            )

    def _claim(self, alert_id: str):
        """Move the next attempt ahead first, so a crash cannot repeat a message forever."""
        with self.db.session() as session:
            alert = session.scalar(
                select(Alert)
                .where(Alert.id == alert_id, Alert.due_at <= now())
                .with_for_update(skip_locked=True)
            )
            if not alert:
                return None
            channel = session.get(AlertChannel, alert.channel_id)
            approval = session.get(Approval, alert.approval_id)
            if (
                not channel
                or not channel.enabled
                or not approval
                or current_status(approval) != "waiting"
            ):
                session.delete(alert)
                return None
            alert.attempts += 1
            last = alert.attempts > len(RETRIES)
            alert.due_at = now() + (RETRIES[alert.attempts - 1] if not last else RETRIES[-1])
            return channel, describe(approval, self.settings.public_url), last

    def _settle(self, alert_id: str, channel_id: str, error: str | None, last: bool):
        with self.db.session() as session:
            alert = session.get(Alert, alert_id)
            if alert and (last or not error):
                session.delete(alert)
            channel = session.get(AlertChannel, channel_id)
            if channel:
                channel.last_error = error
                channel.last_sent_at = channel.last_sent_at if error else now()

    async def _send_one(self, alert_id: str):
        claimed = await run_in_threadpool(self._claim, alert_id)
        if not claimed:
            return
        channel, item, last = claimed
        error = None
        try:
            await self.send(channel, item)
        except AlertError as exc:
            error = str(exc)
            logger.warning("Alert channel %s: %s", channel.id, error)
        await run_in_threadpool(self._settle, alert_id, channel.id, error, last)

    async def test(self, channel: AlertChannel):
        await self.send(channel, example(self.settings.public_url))

    async def send(self, channel: AlertChannel, item: dict):
        target = json.loads(self.vault.open(channel.target, channel_owner(channel.id)))
        try:
            async with asyncio.timeout(SECONDS_TO_SEND):
                if channel.kind == "email":
                    await run_in_threadpool(self._email, target["to"], item)
                elif channel.kind == "slack":
                    await self._post(target["url"], json.dumps(slack_message(item)).encode(), {})
                else:
                    moment = int(time.time())
                    body = json.dumps({"event": "approval.waiting", "approval": item}).encode()
                    await self._post(
                        target["url"],
                        body,
                        {"Reeve-Signature": signature(target["secret"], moment, body)},
                    )
        except TimeoutError:
            raise AlertError("No answer within 15 seconds") from None

    async def _post(self, url: str, body: bytes, headers: dict):
        headers = {"Content-Type": "application/json", "User-Agent": "Reeve", **headers}
        try:
            async with self.http_client() as http:
                response = await http.post(url, content=body, headers=headers)
        except (httpcore2.NetworkError, httpcore2.TimeoutException, httpcore2.ProtocolError):
            raise AlertError("Could not connect to the address") from None
        except (httpx2.HTTPError, ValueError):
            raise AlertError("The address did not accept the message") from None
        if not 200 <= response.status_code < 300:
            raise AlertError(f"The address answered with error {response.status_code}")

    def _email(self, to: str, item: dict):
        server = urlsplit(self.settings.smtp_url)
        if not server.hostname:
            raise AlertError("Email needs REEVE_SMTP_URL")
        message = EmailMessage()
        message["Subject"] = " ".join(f"Approval needed: {item['title']}".split())[:200]
        message["From"], message["To"] = self.settings.email_from, to
        message.set_content(
            f"{item['title']}\n\n"
            f"{item['requested_by']} asked for this through {item['client']} on "
            f"{item['connection']}.\n\nReview it: {item['url']}\n"
        )
        secure = server.scheme == "smtps"
        connect = smtplib.SMTP_SSL if secure else smtplib.SMTP
        try:
            with connect(
                server.hostname, server.port or (465 if secure else 587), timeout=10
            ) as smtp:
                smtp.ehlo()
                if not secure and smtp.has_extn("starttls"):
                    smtp.starttls()
                    secure = True
                if server.username:
                    if not secure:
                        raise AlertError("The mail server offers no encryption for the password")
                    smtp.login(unquote(server.username), unquote(server.password or ""))
                smtp.send_message(message)
        except (OSError, smtplib.SMTPException):
            raise AlertError("The mail server did not accept the message") from None
