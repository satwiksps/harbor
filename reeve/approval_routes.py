"""API routes for rules."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import select

from reeve.models import SavedRule, Setting, now
from reeve.policy import DEFAULT, Policy, default_effect
from reeve.rules import Effect, Rule
from reeve.schemas import Model


def iso(value):
    return value.isoformat() + "Z" if value else None


class DefaultBody(Model):
    effect: Literal["allow", "ask"]


class TryBody(Model):
    rule: Rule
    replaces: str | None = Field(default=None, max_length=36)
    days: int = Field(default=30, ge=1, le=90)


def approval_routes(db, current, admin) -> APIRouter:
    router = APIRouter(prefix="/api")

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

    return router
