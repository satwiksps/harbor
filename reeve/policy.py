"""Apply the saved rules to a call that is about to be made."""

from datetime import UTC, datetime, time
from decimal import Decimal

from sqlalchemy import func, select

from reeve.models import Audit, SavedRule, Setting, User, now
from reeve.rules import Call, Decision, Effect, Rule, Today, decide
from reeve.stores import StoreDetails

DEFAULT = "changes_without_a_rule"
# A call that ended without a clear answer may have worked, so it counts.
MAY_HAVE_HAPPENED = ("success", "error", "timeout", "cancelled", "pending")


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
