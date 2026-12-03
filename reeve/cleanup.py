"""Delete records that nobody needs any more."""

from datetime import timedelta

from sqlalchemy import delete, func, or_, select, update

from reeve.approvals import CLOSED, RUN_LIMIT
from reeve.coordination import database_clock
from reeve.models import (
    ApiKey,
    Approval,
    AppToken,
    Audit,
    Invite,
    Lease,
    LoginSession,
    OAuthClient,
    RateLimit,
    SignInRequest,
    now,
)

# Expired sign-ins, approvals and invitations stay briefly, to help explain a recent problem.
GRACE = timedelta(days=7)
# Anyone can register an app, so ones that nobody connects do not stay forever.
UNUSED_APP = timedelta(days=90)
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


def settle_approvals(db, moment):
    """Write down what time has decided, and forget details nobody needs any more."""
    with db.session() as session:
        session.execute(
            update(Approval)
            .where(Approval.status == "waiting", Approval.expires_at <= moment)
            .values(status="expired", same_request=None)
        )
        session.execute(
            update(Approval)
            .where(Approval.status == "running", Approval.decided_at <= moment - RUN_LIMIT)
            .values(status="unclear")
        )
        # Arguments and results can name customers. The title and changes stay.
        session.execute(
            update(Approval)
            .where(
                Approval.status.in_(CLOSED),
                or_(Approval.decided_at < moment - GRACE, Approval.expires_at < moment - GRACE),
                Approval.arguments.is_not(None),
            )
            .values(arguments=None, result=None)
        )


def clean_up(db, activity_days: int, moment=None) -> dict[str, int]:
    """Return how many records of each kind were deleted. Zero days keeps all activity."""
    moment = moment or now()
    old = moment - GRACE
    settle_approvals(db, moment)
    removed = {
        "sign-ins": delete_in_batches(
            db,
            LoginSession.id,
            or_(LoginSession.expires_at < old, LoginSession.revoked_at < old),
        ),
        "invitations": delete_in_batches(
            db, Invite.id, or_(Invite.expires_at < old, Invite.accepted_at < old)
        ),
        "app requests": delete_in_batches(
            db, SignInRequest.id, SignInRequest.created_at < moment - timedelta(days=1)
        ),
        # Replaced tokens stay until they would have ended, so that a stolen copy is noticed.
        "app tokens": delete_in_batches(db, AppToken.id, AppToken.expires_at < moment),
        "unused apps": delete_in_batches(
            db,
            OAuthClient.id,
            func.coalesce(OAuthClient.last_used_at, OAuthClient.created_at)
            < moment - UNUSED_APP,
            OAuthClient.id.not_in(
                select(ApiKey.client_id).where(
                    ApiKey.kind == "app",
                    ApiKey.client_id.is_not(None),
                    ApiKey.revoked_at.is_(None),
                    ApiKey.expires_at > moment,
                )
            ),
        ),
        "limits": delete_in_batches(db, RateLimit.caller, RateLimit.spent_until < database_clock(db)),
        "leases": delete_in_batches(db, Lease.name, Lease.expires_at < database_clock(db)),
    }
    if activity_days:
        # The record of who decided what lasts as long as the calls themselves.
        removed["approvals"] = delete_in_batches(
            db, Approval.id, Approval.created_at < moment - timedelta(days=activity_days)
        )
        removed["activity records"] = delete_in_batches(
            db, Audit.id, Audit.timestamp < moment - timedelta(days=activity_days)
        )
    return removed
