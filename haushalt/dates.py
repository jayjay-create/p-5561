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


def notify_day(due: date, lead_days: int, today: date) -> date:
    """The next day, today included, on which to remind: weekly from the lead time on,
    daily from 7 days before the due date, and without end after it."""
    start = due - timedelta(days=lead_days)
    daily = due - timedelta(days=7)  # a shorter lead starts daily at once
    if today <= start:
        return start
    if today >= daily:
        return today
    weekly = start + timedelta(weeks=(today - start + timedelta(days=6)).days // 7)
    return min(weekly, daily)
