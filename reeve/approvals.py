"""Requests that wait for a person, and running each approved one exactly once.

The AI client gets a ticket and nothing changes. Reeve keeps the exact arguments, so
what a person approves is what runs, and the client cannot swap them afterwards.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from reeve.models import ApiKey, Approval, User, now
from reeve.security import CHAT, Principal
from reeve.stores.toolbox import Preview

MOST_WAITING = 25
# Longer than any call may take. Later than that, the copy that ran it has stopped.
RUN_LIMIT = timedelta(minutes=5)
CLOSED = ("done", "failed", "unclear", "rejected", "expired")


@dataclass(frozen=True)
class Finished:
    """How an approved call ended."""

    status: str
    result: dict


class PreviewChanged(Exception):
    """The store changed since a person looked at the request."""

    def __init__(self, preview: Preview):
        super().__init__("The store changed since this was requested")
        self.preview = preview


class NoLongerAllowed(Exception):
    """Whoever asked has lost the access that the request relied on."""


class TooManyWaiting(Exception):
    def __init__(self):
        super().__init__(
            f"{MOST_WAITING} requests from this account already wait for approval. Ask for them "
            "to be decided first."
        )


def fingerprint(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()


def seen_version(approval: Approval) -> str:
    """Changes whenever what a reviewer sees changes."""
    return fingerprint(approval.title, approval.changes, approval.notes, approval.arguments)[:16]


def current_status(approval: Approval) -> str:
    """The status including what time has done to it since it was saved."""
    if approval.status == "waiting" and approval.expires_at <= now():
        return "expired"
    if approval.status == "running" and approval.decided_at <= now() - RUN_LIMIT:
        return "unclear"
    return approval.status


def show_preview(approval: Approval, preview: Preview):
    approval.title = preview.title
    approval.changes, approval.notes = list(preview.changes), list(preview.notes)


class Approvals:
    def __init__(self, db, settings, announce=lambda session, approval: None):
        self.db, self.settings = db, settings
        # Queues the alerts in the same transaction, so neither exists without the other.
        self.announce = announce

    def request(self, attempt, upstream, tool, target, preview, decision) -> str:
        """Save a request and return its ID. The same request twice gets the same ID."""
        for tries_left in (2, 1, 0):
            try:
                return self._save(attempt, upstream, tool, target, preview, decision)
            except IntegrityError:
                # Another call saved the same request a moment ago. The next try finds it.
                if not tries_left:
                    raise

    def _save(self, attempt, upstream, tool, target, preview, decision) -> str:
        principal = attempt.principal
        same = fingerprint(principal.id, target, attempt.name, attempt.arguments)
        with self.db.session() as session:
            earlier = session.scalar(
                select(Approval).where(Approval.same_request == same).with_for_update()
            )
            if earlier and current_status(earlier) == "waiting":
                return earlier.id
            if earlier:
                earlier.status, earlier.same_request = current_status(earlier), None
                session.flush()
            waiting = session.scalar(
                select(func.count())
                .select_from(Approval)
                .where(
                    Approval.user_id == principal.id,
                    Approval.status == "waiting",
                    Approval.expires_at > now(),
                )
            )
            if waiting >= MOST_WAITING:
                raise TooManyWaiting()
            key = session.get(ApiKey, principal.key_id) if principal.key_id else None
            approval = Approval(
                same_request=same,
                user_id=principal.id,
                user_name=principal.name,
                key_id=principal.key_id,
                client=key.name if key else CHAT,
                server_id=upstream.id,
                server_name=upstream.name,
                tool=tool["name"],
                public_name=attempt.name,
                target_hash=target,
                arguments=attempt.arguments,
                rules=list(decision.rules),
                second_person=decision.second_person,
                expires_at=now() + timedelta(hours=self.settings.approval_hours),
            )
            show_preview(approval, preview)
            session.add(approval)
            session.flush()
            self.announce(session, approval)
            return approval.id

    def find(self, approval_id: str, principal) -> Approval:
        with self.db.session() as session:
            approval = session.get(Approval, approval_id)
            if not approval or (principal.role != "admin" and approval.user_id != principal.id):
                raise HTTPException(404, "Approval not found")
            return approval

    def _waiting(self, session, approval_id: str, principal) -> Approval:
        approval = session.scalar(
            select(Approval).where(Approval.id == approval_id).with_for_update()
        )
        if not approval or (principal.role != "admin" and approval.user_id != principal.id):
            raise HTTPException(404, "Approval not found")
        status = current_status(approval)
        if status == "expired":
            raise HTTPException(409, "This request expired. Ask the AI client to send it again.")
        if status != "waiting":
            raise HTTPException(409, f"This request is already {status}")
        return approval

    def reject(self, approval_id: str, principal, reason: str) -> Approval:
        """An administrator can turn a request down, and people can take back their own."""
        with self.db.session() as session:
            approval = self._waiting(session, approval_id, principal)
            approval.status, approval.same_request = "rejected", None
            approval.decided_at, approval.reason = now(), reason.strip() or None
            approval.decided_by, approval.decided_by_name = principal.id, principal.name
            return approval

    def _start(self, approval_id: str, principal, version: str) -> Approval:
        with self.db.session() as session:
            approval = self._waiting(session, approval_id, principal)
            if approval.second_person and approval.user_id == principal.id:
                raise HTTPException(
                    403, "A rule asks for a second person. Someone else has to approve this."
                )
            if version != seen_version(approval):
                raise HTTPException(409, "This request changed. Review it again.")
            approval.status, approval.same_request = "running", None
            approval.decided_at = now()
            approval.decided_by, approval.decided_by_name = principal.id, principal.name
            return approval

    def _finish(self, approval_id: str, status: str, result: dict | None):
        with self.db.session() as session:
            approval = session.get(Approval, approval_id)
            approval.status, approval.result = status, result

    def _review_again(self, approval: Approval, preview: Preview):
        with self.db.session() as session:
            row = session.get(Approval, approval.id)
            row.status = "waiting"
            row.decided_at = row.decided_by = row.decided_by_name = None
            show_preview(row, preview)

    async def approve(self, run, approval_id: str, principal, version: str) -> Approval:
        """Run a request that `principal` reviewed. `run` makes the call, once."""
        approval = self._start(approval_id, principal, version)
        try:
            finished = await run(approval)
        except PreviewChanged as changed:
            self._review_again(approval, changed.preview)
            raise HTTPException(
                409, "The store changed since this was requested. Review the new values."
            ) from None
        except BaseException:
            # Stopped half way. Nobody can say whether the change arrived.
            self._finish(approval_id, "unclear", None)
            raise
        self._finish(approval_id, finished.status, finished.result)
        return self.find(approval_id, principal)

    def requester(self, approval: Approval) -> Principal:
        """The person who asked, as they are now. The call runs with their access."""
        with self.db.session() as session:
            user = session.get(User, approval.user_id)
            if not user or not user.active:
                raise NoLongerAllowed("The person who asked for this has no access any more")
            key = session.get(ApiKey, approval.key_id) if approval.key_id else None
            if approval.key_id and (not key or key.revoked_at):
                raise NoLongerAllowed("The API key that asked for this has been revoked")
            return Principal(
                user.id,
                user.email,
                user.name,
                user.role,
                key_id=approval.key_id,
                read_only=bool(key and key.read_only),
                client=approval.client,
            )
