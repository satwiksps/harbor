"""Delete records that nobody needs any more."""

from datetime import timedelta

from sqlalchemy import delete, or_, select

from reeve.coordination import database_clock
from reeve.models import Audit, Confirmation, Invite, Lease, LoginSession, RateLimit, now

# Expired sign-ins, approvals and invitations stay briefly, to help explain a recent problem.
GRACE = timedelta(days=7)
# Small batches keep each transaction short on an installation with years of history.
BATCH = 1000


def delete_in_batches(db, column, *conditions) -> int:
    removed = 0
    while True:
        with db.session() as session:
            count = session.execute(
                delete(column.class_).where(
                    column.in_(select(column).where(*conditions).limit(BATCH))
                )
            ).rowcount
        removed += count
        if count < BATCH:
            return removed


def clean_up(db, activity_days: int, moment=None) -> dict[str, int]:
    """Return how many records of each kind were deleted. Zero days keeps all activity."""
    moment = moment or now()
    old = moment - GRACE
    removed = {
        # Approvals point at sign-ins, so they go first.
        "approvals": delete_in_batches(db, Confirmation.id, Confirmation.expires_at < old),
        "sign-ins": delete_in_batches(
            db,
            LoginSession.id,
            or_(LoginSession.expires_at < old, LoginSession.revoked_at < old),
            LoginSession.id.not_in(select(Confirmation.session_id)),
        ),
        "invitations": delete_in_batches(
            db, Invite.id, or_(Invite.expires_at < old, Invite.accepted_at < old)
        ),
        "limits": delete_in_batches(db, RateLimit.caller, RateLimit.spent_until < database_clock(db)),
        "leases": delete_in_batches(db, Lease.name, Lease.expires_at < database_clock(db)),
    }
    if activity_days:
        removed["activity records"] = delete_in_batches(
            db, Audit.id, Audit.timestamp < moment - timedelta(days=activity_days)
        )
    return removed
