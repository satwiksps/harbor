"""What Reeve learns about a store when it connects, and dates in that store's time."""

import re
from dataclasses import asdict, dataclass, fields
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import Literal
from zoneinfo import ZoneInfo

from reeve.stores.toolbox import StoreError

Period = Literal[
    "all", "today", "yesterday", "last_7_days", "last_30_days", "this_month", "last_month"
]


@dataclass(frozen=True)
class StoreDetails:
    name: str
    currency: str
    decimals: int
    timezone: str
    # Set when the store needs signed requests, to the address its signatures are checked
    # against. That can differ from the address Reeve connects to.
    signing_url: str = ""

    @classmethod
    def load(cls, saved: dict | None) -> "StoreDetails | None":
        """Read saved details. Ones from an incompatible version count as missing."""
        known = {field.name for field in fields(cls)}
        try:
            return cls(**{key: value for key, value in (saved or {}).items() if key in known})
        except TypeError:
            return None

    def save(self) -> dict:
        return asdict(self)

    @property
    def zone(self) -> tzinfo:
        return read_zone(self.timezone)


def read_zone(name: str) -> tzinfo:
    """Accept a region such as Asia/Kolkata or a fixed offset such as UTC+05:30."""
    if offset := re.fullmatch(r"UTC([+-])(\d\d):(\d\d)", name):
        sign, hours, minutes = offset.groups()
        value = timedelta(hours=int(hours), minutes=int(minutes))
        return timezone(-value if sign == "-" else value)
    return ZoneInfo(name)


def dates_for(
    period: Period, first: date | None, last: date | None, zone: tzinfo, now: datetime | None = None
) -> tuple[date | None, date | None]:
    """The first and last day asked for, both included, on the store's calendar."""
    if first or last:
        if period != "all":
            raise StoreError("Give a period or dates, not both")
        if first and last and first > last:
            raise StoreError("The first day comes after the last one")
        return first, last
    today = (now or datetime.now(timezone.utc)).astimezone(zone).date()
    month = today.replace(day=1)
    match period:
        case "today":
            return today, today
        case "yesterday":
            return today - timedelta(days=1), today - timedelta(days=1)
        case "last_7_days":
            return today - timedelta(days=6), today
        case "last_30_days":
            return today - timedelta(days=29), today
        case "this_month":
            return month, today
        case "last_month":
            end = month - timedelta(days=1)
            return end.replace(day=1), end
    return None, None
