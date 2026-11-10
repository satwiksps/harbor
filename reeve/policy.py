"""Apply the saved rules to calls: the one being made now, and past ones from Activity."""

from collections import defaultdict
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import func, select

from reeve.models import Audit, SavedRule, Setting, Upstream, User, now
from reeve.rules import Call, Decision, Effect, Rule, Today, decide
from reeve.stores import StoreDetails

DEFAULT = "changes_without_a_rule"
# A call that ended without a clear answer may have worked, so it counts.
MAY_HAVE_HAPPENED = ("success", "error", "timeout", "cancelled", "pending")
REPLAY_ROWS = 5000


def default_effect(session) -> Effect:
    saved = session.get(Setting, DEFAULT)
    return saved.value if saved else "ask"


def saved_rules(session) -> list[Rule]:
    rows = session.scalars(select(SavedRule).order_by(SavedRule.created_at, SavedRule.id))
    return [Rule.model_validate(row.rule) for row in rows]


def zone_of(upstream):
    """Days follow the store's calendar. Other connections have none, so they use UTC."""
    details = StoreDetails.load(upstream.details) if upstream else None
    return details.zone if details else UTC


def start_of_day(zone, moment: datetime) -> datetime:
    local = moment.replace(tzinfo=UTC).astimezone(zone)
    return datetime.combine(local.date(), time.min, zone).astimezone(UTC).replace(tzinfo=None)


def so_far_today(session, rule: Rule, call: Call, zone, audit_id: str) -> Today:
    conditions = [
        Audit.server_id == call.connection_id,
        Audit.id != audit_id,
        Audit.outcome.in_(MAY_HAVE_HAPPENED),
        Audit.timestamp >= start_of_day(zone, now()),
        Audit.tool.in_(rule.tools) if rule.tools else Audit.changes.is_(True),
    ]
    match rule.people.who:
        case "only":
            conditions.append(Audit.user_id.in_(rule.people.ids))
        case "except":
            conditions.append(Audit.user_id.not_in(rule.people.ids))
        case "members" | "administrators" as who:
            role = "member" if who == "members" else "admin"
            conditions.append(Audit.user_id.in_(select(User.id).where(User.role == role)))
    if rule.currency:
        conditions.append(Audit.currency == rule.currency)
    calls, amount = session.execute(
        select(func.count(), func.sum(Audit.amount)).where(*conditions)
    ).one()
    return Today(calls, Decimal(str(amount or 0)))


class Policy:
    def __init__(self, db):
        self.db = db

    def decide(self, call: Call, upstream, audit_id: str) -> Decision:
        zone = zone_of(upstream)
        with self.db.session() as session:
            return decide(
                saved_rules(session),
                call,
                default_effect(session),
                lambda rule: so_far_today(session, rule, call, zone, audit_id),
            )

    def try_out(self, candidate: Rule, replaces: str | None, days: int) -> dict:
        """What a rule would have done to past requests, as if each of them had gone ahead."""
        since = now() - timedelta(days=days)
        with self.db.session() as session:
            rows = session.execute(
                select(Audit, User.role)
                .join(User, User.id == Audit.user_id)
                .where(
                    Audit.timestamp >= since,
                    Audit.tool.is_not(None),
                    # The run of an approved request repeats the request itself.
                    Audit.approved_by.is_(None),
                    Audit.outcome != "invalid_arguments",
                    Audit.tool.in_(candidate.tools) if candidate.tools else Audit.changes.is_(True),
                )
                .order_by(Audit.timestamp.desc(), Audit.id)
                .limit(REPLAY_ROWS)
            ).all()
            zones = {row.id: zone_of(row) for row in session.scalars(select(Upstream))}
            others = [
                Rule.model_validate(row.rule)
                for row in session.scalars(select(SavedRule))
                if row.id != replaces
            ]
            default = default_effect(session)
        candidate = candidate.model_copy(update={"enabled": True})
        rules, spent = [*others, candidate], defaultdict(Today)
        matched = []
        for audit, role in reversed(rows):
            call = Call(
                audit.user_id,
                role,
                audit.server_id,
                audit.tool,
                audit.changes,
                audit.amount,
                audit.currency,
                audit.percent,
            )
            day = start_of_day(zones.get(audit.server_id, UTC), audit.timestamp)

            def key(rule, call=call, day=day):
                return (id(rule), call.connection_id, day)

            applies = candidate.applies(call, lambda rule: spent[key(rule)])
            if applies:
                decision = decide(rules, call, default, lambda rule: spent[key(rule)])
                matched.append((audit, decision.effect))
            for rule in rules:
                if rule.covers(call) and (not rule.currency or call.currency == rule.currency):
                    before = spent[key(rule)]
                    spent[key(rule)] = Today(
                        before.calls + 1, before.amount + (call.amount or Decimal(0))
                    )
        return {
            "days": days,
            "checked": len(rows),
            "complete": len(rows) < REPLAY_ROWS,
            "matched": len(matched),
            "examples": [
                {
                    "timestamp": audit.timestamp.isoformat() + "Z",
                    "user_name": audit.user_name,
                    "server_name": audit.server_name,
                    "tool": audit.tool,
                    "amount": None
                    if audit.amount is None
                    else format(audit.amount.normalize(), "f"),
                    "currency": audit.currency,
                    "percent": None
                    if audit.percent is None
                    else format(audit.percent.normalize(), "f"),
                    # Another rule can be stricter than the one being tried.
                    "effect": effect,
                }
                for audit, effect in matched[-20:][::-1]
            ],
        }
