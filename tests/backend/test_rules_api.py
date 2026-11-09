"""Managing rules, and trying one on past calls before it counts."""
# ruff: noqa: F811

from datetime import UTC, datetime
from types import SimpleNamespace

from reeve.models import Upstream
from reeve.policy import start_of_day
from reeve.stores.details import StoreDetails, read_zone
from tests.backend.test_backend import (  # noqa: F401
    environment,
    member_client,
    seed_upstream,
    use_client,
)


def test_days_start_at_midnight_in_the_store():
    moment = datetime(2026, 12, 24, 19, 0)
    kolkata = read_zone("Asia/Kolkata")
    # 19:00 in UTC is 00:30 the next day in India.
    assert start_of_day(kolkata, moment) == datetime(2026, 12, 24, 18, 30)
    assert start_of_day(UTC, moment) == datetime(2026, 12, 24)
    from reeve.policy import zone_of

    details = StoreDetails("Tea", "INR", 2, "Asia/Kolkata").save()
    assert zone_of(SimpleNamespace(details=details)) == kolkata
    assert zone_of(Upstream(details=None)) is UTC and zone_of(None) is UTC
