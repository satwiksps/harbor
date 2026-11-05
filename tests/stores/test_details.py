from datetime import UTC, date, datetime

import pytest

from reeve.stores.details import StoreDetails, dates_for, read_zone
from reeve.stores.toolbox import StoreError

KOLKATA = read_zone("Asia/Kolkata")
# Already the 1st of January in India, still December in UTC.
NEW_YEAR = datetime(2026, 12, 31, 19, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("period", "first", "last"),
    [
        ("today", date(2027, 1, 1), date(2027, 1, 1)),
        ("yesterday", date(2026, 12, 31), date(2026, 12, 31)),
        ("last_7_days", date(2026, 12, 26), date(2027, 1, 1)),
        ("last_30_days", date(2026, 12, 3), date(2027, 1, 1)),
        ("this_month", date(2027, 1, 1), date(2027, 1, 1)),
        ("last_month", date(2026, 12, 1), date(2026, 12, 31)),
        ("all", None, None),
    ],
)
def test_periods_use_the_store_calendar(period, first, last):
    assert dates_for(period, None, None, KOLKATA, NEW_YEAR) == (first, last)


def test_the_same_moment_is_another_day_elsewhere():
    new_york = read_zone("America/New_York")
    assert dates_for("today", None, None, new_york, NEW_YEAR)[0] == date(2026, 12, 31)


def test_dates_replace_a_period_but_do_not_mix_with_one():
    first, last = date(2026, 3, 1), date(2026, 3, 5)
    assert dates_for("all", first, last, KOLKATA) == (first, last)
    assert dates_for("all", first, None, KOLKATA) == (first, None)
    with pytest.raises(StoreError, match="not both"):
        dates_for("today", first, last, KOLKATA)
    with pytest.raises(StoreError, match="after the last"):
        dates_for("all", last, first, KOLKATA)


@pytest.mark.parametrize(
    ("name", "hours"), [("UTC+05:30", 5.5), ("UTC-03:00", -3), ("UTC+00:00", 0)]
)
def test_fixed_offsets_work_as_time_zones(name, hours):
    assert read_zone(name).utcoffset(None).total_seconds() == hours * 3600


def test_saved_details_survive_a_newer_version():
    details = StoreDetails("Tea", "JPY", 0, "Asia/Tokyo")
    assert StoreDetails.load(details.save()) == details
    assert StoreDetails.load({**details.save(), "added_later": True}) == details
    assert StoreDetails.load({"name": "Tea"}) is None
    assert StoreDetails.load(None) is None
