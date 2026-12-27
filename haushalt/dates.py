"""Calendar arithmetic. Pure."""

from calendar import monthrange
from datetime import date, timedelta


def month_end(year: int, month: int) -> int:
    return monthrange(year, month)[1]


def shift(start: date, count: int, unit: str) -> date:
    """Move a date; months and years clamp, and a month end stays a month end."""
    if unit == "days":
        return start + timedelta(days=count)
    if unit == "weeks":
        return start + timedelta(weeks=count)
    months = count * 12 if unit == "years" else count
    year, month0 = divmod(start.year * 12 + start.month - 1 + months, 12)
    last = month_end(year, month0 + 1)
    at_end = start.day == month_end(start.year, start.month)
    return date(year, month0 + 1, last if at_end else min(start.day, last))
