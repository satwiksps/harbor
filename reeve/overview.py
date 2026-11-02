"""What the Overview shows: what AI clients did, day by day."""

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import case, func, select

from reeve.models import ApiKey, Approval, Audit, Invite, SavedRule, User, now
from reeve.policy import default_effect

FAILED = ("error", "tool_error", "timeout", "invalid_arguments")
# A request that waits is shown where people decide, and its run has an entry of its own.
SETTLED = ("success", "denied", "cancelled", "error", "tool_error", "timeout")
RECENT = 6


def time_zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (LookupError, ValueError, OSError):
        return ZoneInfo("UTC")


def day_starts(days: int, zone: ZoneInfo, moment: datetime) -> list[tuple[str, datetime]]:
    """The last days as people there count them, each with its first moment in UTC."""
    today = moment.replace(tzinfo=UTC).astimezone(zone).date()
    dates = [today - timedelta(days=back) for back in range(days - 1, -1, -1)]
    return [
        (
            date.isoformat(),
            datetime.combine(date, time(), zone).astimezone(UTC).replace(tzinfo=None),
        )
        for date in dates
    ]


def in_words(row: Audit) -> str:
    return row.title or (row.tool or row.tool_name).replace("_", " ").capitalize()


def overview(db, principal, days: int, zone: str, moment: datetime | None = None) -> dict:
    starts = day_starts(days, time_zone(zone), moment or now())
    mine = [] if principal.role == "admin" else [Audit.user_id == principal.id]
    since = starts[0][1]
    # The day is worked out once, in a subquery. PostgreSQL sees two uses of the same
    # expression with parameters as different ones.
    calls = (
        select(
            case(
                *((Audit.timestamp < start, index) for index, (_, start) in enumerate(starts[1:])),
                else_=days - 1,
            ).label("day"),
            Audit.changes,
            Audit.outcome,
        )
        .where(Audit.timestamp >= since, *mine)
        .subquery()
    )
    result = {
        "days": [{"date": date, "changes": 0, "lookups": 0} for date, _ in starts],
        "changes": 0,
        "lookups": 0,
        "blocked": 0,
        "failed": 0,
    }
    with db.session() as session:
        for day, changes, outcome, count in session.execute(
            select(calls, func.count()).group_by(*calls.c)
        ):
            if outcome == "success":
                kind = "changes" if changes else "lookups"
                result["days"][day][kind] += count
                result[kind] += count
            elif outcome == "denied":
                result["blocked"] += count
            elif outcome in FAILED:
                result["failed"] += count
        result["turned_down"] = session.scalar(
            select(func.count())
            .select_from(Approval)
            .where(
                Approval.status == "rejected",
                Approval.decided_at >= since,
                # Taking back one's own request is not a refusal.
                Approval.decided_by != Approval.user_id,
                *([] if principal.role == "admin" else [Approval.user_id == principal.id]),
            )
        )
        result["recent"] = [
            {
                "id": row.id,
                "timestamp": row.timestamp.isoformat() + "Z",
                "title": in_words(row),
                "user_name": row.user_name,
                "client": row.client,
                "outcome": row.outcome,
                "rule": row.rule,
                "approved_by": row.approved_by,
                "error": row.error,
            }
            for row in session.scalars(
                select(Audit)
                .where(Audit.changes.is_(True), Audit.outcome.in_(SETTLED), *mine)
                .order_by(Audit.timestamp.desc(), Audit.id.desc())
                .limit(RECENT)
            )
        ]
        if principal.role == "admin":

            def any_of(query):
                return session.scalar(select(query.exists()))

            result["setup"] = {
                "has_client": any_of(select(ApiKey.id).where(ApiKey.revoked_at.is_(None))),
                "has_rules": default_effect(session) != "ask" or any_of(select(SavedRule.id)),
                "has_team": any_of(select(User.id).where(User.id != principal.id))
                or any_of(select(Invite.id)),
            }
    return result
