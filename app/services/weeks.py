"""Week arithmetic in the household's timezone. Weeks start Monday."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from .. import config


def today() -> date:
    return datetime.now(ZoneInfo(config.TZ_NAME)).date()


def week_start(d: date | None = None) -> date:
    d = d or today()
    return d - timedelta(days=d.weekday())


def parse_week(value: str | None) -> date:
    """Accepts YYYY-MM-DD (any day of the week) or None for the current week; returns the Monday."""
    if not value:
        return week_start()
    try:
        return week_start(date.fromisoformat(value))
    except ValueError:
        from fastapi import HTTPException
        raise HTTPException(400, "week must be YYYY-MM-DD")
