"""API routes for approvals, rules and alerts."""

import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field, field_validator, model_validator
from sqlalchemy import func, select

from reeve.alerts import AlertError, channel_owner
from reeve.approvals import current_status, seen_version
from reeve.models import AlertChannel, Approval, SavedRule, Setting, now, uid
from reeve.network import validate_url
from reeve.policy import DEFAULT, Policy, default_effect
from reeve.rules import Effect, Rule
from reeve.schemas import Model, clean_email, clean_name
from reeve.security import random_token


def iso(value):
    return value.isoformat() + "Z" if value else None


def public_approval(approval: Approval, principal) -> dict:
    status = current_status(approval)
    own = approval.user_id == principal.id
    return {
        "id": approval.id,
        "status": status,
        "title": approval.title,
        "changes": approval.changes,
        "notes": approval.notes,
        "arguments": approval.arguments,
        "rules": approval.rules,
        "requested_by": approval.user_name,
        "own": own,
        "client": approval.client,
        "server_name": approval.server_name,
        "tool": approval.tool,
        "created_at": iso(approval.created_at),
        "expires_at": iso(approval.expires_at),
        "decided_at": iso(approval.decided_at),
        "decided_by": approval.decided_by_name,
        "reason": approval.reason,
        "answer": answer(approval),
        "version": seen_version(approval),
        "second_person": approval.second_person,
        "can_approve": status == "waiting"
        and principal.role == "admin"
        and not (approval.second_person and own),
    }


def answer(approval: Approval) -> str | None:
    """What the tool said, in a sentence where there is one."""
    result = approval.result or {}
    summary = (result.get("structuredContent") or {}).get("summary")
    if isinstance(summary, str):
        return summary
    return next(
        (block["text"][:2000] for block in result.get("content", []) if block["type"] == "text"),
        None,
    )


class ApproveBody(Model):
    # Proves which version of the request the person was looking at.
    version: str = Field(max_length=64)


class RejectBody(Model):
    reason: str = Field(default="", max_length=500)


class DefaultBody(Model):
    effect: Literal["allow", "ask"]


class TryBody(Model):
    rule: Rule
    replaces: str | None = Field(default=None, max_length=36)
    days: int = Field(default=30, ge=1, le=90)


class ChannelBody(Model):
    kind: Literal["slack", "webhook", "email"]
    name: str = Field(min_length=1, max_length=100)
    url: str | None = Field(default=None, max_length=2048)
    email: str | None = None
    normalize_name = field_validator("name")(clean_name)

    @model_validator(mode="after")
    def check_target(self):
        if self.kind == "email":
            self.email, self.url = clean_email(self.email or ""), None
        else:
            self.url, self.email = (self.url or "").strip(), None
            if not self.url:
                raise ValueError("Enter the address to send to")
        return self


class ChannelUpdate(Model):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    enabled: bool | None = None
    normalize_name = field_validator("name")(clean_name)


def public_channel(channel: AlertChannel, hint: str) -> dict:
    return {
        "id": channel.id,
        "kind": channel.kind,
        "name": channel.name,
        "target": hint,
        "enabled": channel.enabled,
        "last_sent_at": iso(channel.last_sent_at),
        "last_error": channel.last_error,
    }


def approval_routes(db, settings, vault, gateway, alerts, current, admin) -> APIRouter:
    router = APIRouter(prefix="/api")
    approvals = gateway.approvals

    @router.get("/approvals")
    def list_approvals(
        status: Literal["waiting", "decided"] = "waiting",
        limit: int = Query(50, ge=1, le=200),
        offset: int = Query(0, ge=0),
        principal=Depends(current),
    ):
        waiting = (Approval.status == "waiting") & (Approval.expires_at > now())
        conditions = [waiting if status == "waiting" else ~waiting]
        if principal.role != "admin":
            conditions.append(Approval.user_id == principal.id)
        order = (
            Approval.created_at.asc()
            if status == "waiting"
            else func.coalesce(Approval.decided_at, Approval.expires_at).desc()
        )
        with db.session() as session:
            total = session.scalar(select(func.count()).select_from(Approval).where(*conditions))
            rows = session.scalars(
                select(Approval).where(*conditions).order_by(order, Approval.id).limit(limit)
                .offset(offset)
            )
            return {"total": total, "items": [public_approval(row, principal) for row in rows]}

    @router.get("/approvals/{approval_id}")
    def read_approval(approval_id: str, principal=Depends(current)):
        return public_approval(approvals.find(approval_id, principal), principal)

    @router.post("/approvals/{approval_id}/approve")
    async def approve(approval_id: str, body: ApproveBody, principal=Depends(admin)):
        approval = await approvals.approve(
            gateway.run_approved, approval_id, principal, body.version
        )
        return public_approval(approval, principal)

    @router.post("/approvals/{approval_id}/reject")
    def reject(approval_id: str, body: RejectBody, principal=Depends(current)):
        return public_approval(approvals.reject(approval_id, principal, body.reason), principal)

    def public_rule(row: SavedRule) -> dict:
        return {"id": row.id, **Rule.model_validate(row.rule).model_dump()}

    def require(session, model, item_id):
        row = session.get(model, item_id)
        if not row:
            raise HTTPException(404, "It no longer exists")
        return row

    @router.get("/rules")
    def list_rules(principal=Depends(current)):
        with db.session() as session:
            rows = session.scalars(select(SavedRule).order_by(SavedRule.created_at, SavedRule.id))
            return {"default": default_effect(session), "rules": [public_rule(r) for r in rows]}

    @router.put("/rules/default")
    def set_default(body: DefaultBody, principal=Depends(admin)) -> dict[str, Effect]:
        with db.session() as session:
            session.merge(Setting(name=DEFAULT, value=body.effect))
        return {"default": body.effect}

    @router.post("/rules", status_code=201)
    def add_rule(body: Rule, principal=Depends(admin)):
        with db.session() as session:
            row = SavedRule(rule=body.model_dump())
            session.add(row)
            session.flush()
            return public_rule(row)

    @router.put("/rules/{rule_id}")
    def change_rule(rule_id: str, body: Rule, principal=Depends(admin)):
        with db.session() as session:
            row = require(session, SavedRule, rule_id)
            row.rule, row.updated_at = body.model_dump(), now()
            return public_rule(row)

    @router.delete("/rules/{rule_id}")
    def remove_rule(rule_id: str, principal=Depends(admin)):
        with db.session() as session:
            session.delete(require(session, SavedRule, rule_id))
        return {"status": "removed"}

    @router.post("/rules/try")
    def try_rule(body: TryBody, principal=Depends(admin)):
        return Policy(db).try_out(body.rule, body.replaces, body.days)

    def hint(channel: AlertChannel) -> str:
        """Enough to recognize a channel. A webhook's path is as good as a password."""
        target = json.loads(vault.open(channel.target, channel_owner(channel.id)))
        return target.get("to") or target["url"].split("/")[2]

    @router.get("/alerts")
    def list_channels(principal=Depends(admin)):
        with db.session() as session:
            rows = session.scalars(select(AlertChannel).order_by(AlertChannel.created_at))
            return {
                "email_ready": bool(settings.smtp_url and settings.email_from),
                "channels": [public_channel(row, hint(row)) for row in rows],
            }

    @router.post("/alerts", status_code=201)
    def add_channel(body: ChannelBody, principal=Depends(admin)):
        secret = None
        if body.kind == "email":
            if not (settings.smtp_url and settings.email_from):
                raise HTTPException(422, "Set REEVE_SMTP_URL and REEVE_EMAIL_FROM to send email")
            target = {"to": body.email}
        else:
            try:
                # Some services put their key behind a question mark, which is fine here.
                validate_url(body.url.split("?")[0], settings.internal_hosts)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None
            target = {"url": body.url}
            if body.kind == "webhook":
                secret = target["secret"] = "reeve_wh_" + random_token()
        channel_id = uid()
        with db.session() as session:
            channel = AlertChannel(
                id=channel_id,
                kind=body.kind,
                name=body.name,
                target=vault.seal(json.dumps(target), channel_owner(channel_id)),
            )
            session.add(channel)
            session.flush()
            # Shown once. The receiver needs it to check signatures.
            return {"channel": public_channel(channel, hint(channel)), "secret": secret}

    @router.patch("/alerts/{channel_id}")
    def change_channel(channel_id: str, body: ChannelUpdate, principal=Depends(admin)):
        with db.session() as session:
            channel = require(session, AlertChannel, channel_id)
            if body.name:
                channel.name = body.name
            if body.enabled is not None:
                channel.enabled = body.enabled
            return public_channel(channel, hint(channel))

    @router.delete("/alerts/{channel_id}")
    def remove_channel(channel_id: str, principal=Depends(admin)):
        with db.session() as session:
            session.delete(require(session, AlertChannel, channel_id))
        return {"status": "removed"}

    @router.post("/alerts/{channel_id}/test")
    async def test_channel(channel_id: str, principal=Depends(admin)):
        with db.session() as session:
            channel = require(session, AlertChannel, channel_id)
        try:
            await alerts.test(channel)
        except AlertError as exc:
            raise HTTPException(422, f"{exc}.") from None
        return {"status": "sent"}

    return router
