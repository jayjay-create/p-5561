"""What is open, what a tick does and what the wall shows. Pure."""

from collections.abc import Iterator
from datetime import date
from itertools import count
from typing import Any

from haushalt.dates import shift

Entry = dict[str, Any]

CANCELLATION = "cancellation"
KIND_LABELS = {
    "maintenance": "Wartung",
    "inspection": "Prüftermin",
    CANCELLATION: "Kündigungsfrist",
}
MONTHS = (
    "Januar Februar März April Mai Juni Juli August September Oktober November Dezember"
).split()


def term_ends(entry: Entry, start: date) -> Iterator[date]:
    """The term ends from `start` on, computed from the contract end so none drifts."""
    first = date.fromisoformat(entry["contract_end"])
    if entry["renewal"] is None:
        if first >= start:
            yield first
        return
    every, unit = entry["renewal"]
    for k in count():
        end = shift(first, k * every, unit)
        if end >= start:
            yield end


def deadline(entry: Entry, end: date) -> date:
    every, unit = entry["notice"]
    return shift(end, -every, unit)


def first_term(entry: Entry, watched: date) -> date:
    """The first term whose deadline is `watched` or later; without renewal the only one."""
    if entry["renewal"] is None:
        return date.fromisoformat(entry["contract_end"])
    start = date.fromisoformat(entry["contract_end"])
    return next(end for end in term_ends(entry, start) if deadline(entry, end) >= watched)


def occurrences(entry: Entry, today: date) -> list[tuple[str, date]]:
    """The open occurrences of an entry as (key, due date)."""
    if entry["kind"] != CANCELLATION:
        return [(entry["due"], date.fromisoformat(entry["due"]))]
    if entry["ended"]:
        return []
    found = []
    for end in term_ends(entry, date.fromisoformat(entry["first_open"])):
        if end.isoformat() in entry["decided"]:
            continue
        due = deadline(entry, end)
        found.append((end.isoformat(), due))
        if due >= today:
            break
    return found


def tick(entry: Entry, key: str, done: date, today: date) -> bool:
    """Tick one occurrence off. A key that is not open changes nothing."""
    if key not in [open_key for open_key, _ in occurrences(entry, today)]:
        return False
    if entry["kind"] == CANCELLATION:
        entry["decided"].append(key)
        # Keep only what was decided out of order: terms before first_open need no record.
        while entry["renewal"] and entry["first_open"] in entry["decided"]:
            current = date.fromisoformat(entry["first_open"])
            entry["decided"].remove(entry["first_open"])
            later = term_ends(entry, current)
            next(later)
            entry["first_open"] = next(later).isoformat()
        return True
    every, unit = entry["every"]
    if entry["mode"] == "after_completion":
        entry["due"] = shift(done, every, unit).isoformat()
        entry["last_done"] = done.isoformat()
    else:
        anchor = date.fromisoformat(entry["anchor"])
        after = max(date.fromisoformat(entry["due"]), done)
        steps = (shift(anchor, k * every, unit) for k in count())
        entry["due"] = next(d for d in steps if d > after).isoformat()
    return True


def countdown(entry: Entry, due: date, today: date) -> str:
    days = (due - today).days
    if days < 0:
        if entry["kind"] == CANCELLATION:
            return "Frist verpasst"
        return "seit 1 Tag überfällig" if days == -1 else f"seit {-days} Tagen überfällig"
    return "heute" if days == 0 else "morgen" if days == 1 else f"in {days} Tagen"


def tone(due: date, today: date) -> str:
    days = (due - today).days
    return "overdue" if days < 0 else "soon" if days <= 14 else "later"


def wall_item(entry_id: str, entry: Entry, key: str, due: date, today: date) -> dict[str, Any]:
    can = ["tick", "change", "delete"]
    if entry["kind"] == CANCELLATION:
        can.append("cancel")
    return {
        "ref": {"entry": entry_id, "key": key},
        "title": entry["title"],
        "kind": entry["kind"],
        "kind_label": KIND_LABELS[entry["kind"]],
        "due": due.isoformat(),
        "due_text": due.strftime("%d.%m."),
        "day": due.day,
        "tone": tone(due, today),
        "label": countdown(entry, due, today),
        "can": can,
    }


def wall(entries: dict[str, Entry], today: date) -> dict[str, Any]:
    open_items: list[dict[str, Any]] = []
    decided: list[dict[str, Any]] = []
    for entry_id, entry in entries.items():
        found = occurrences(entry, today)
        for key, due in found:
            open_items.append(wall_item(entry_id, entry, key, due, today))
        if not found and not entry.get("ended"):
            # A contract without renewal that was ticked stays here, to be changed or deleted.
            end = date.fromisoformat(entry["first_open"])
            item = wall_item(entry_id, entry, end.isoformat(), deadline(entry, end), today)
            item |= {"tone": "later", "label": "entschieden", "can": ["change", "delete"]}
            decided.append(item)
    open_items.sort(key=lambda item: (item["due"], item["title"].casefold()))

    first = today.replace(day=1)
    months = []
    for offset in range(12):
        start = shift(first, offset, "months")
        following = shift(first, offset + 1, "months")
        low = date.min if offset == 0 else start
        inside = [i for i in open_items if low.isoformat() <= i["due"] < following.isoformat()]
        months.append(
            {
                "label": f"{MONTHS[start.month - 1]} {start.year}",
                # `following` is the first of a month, so the day before it is the length.
                "days": (following - start).days,
                "today": today.day if offset == 0 else None,
                "items": inside,
            }
        )
    end_of_window = shift(first, 12, "months").isoformat()
    beyond = [i for i in open_items if i["due"] >= end_of_window] + decided
    return {
        "empty": not open_items and not decided,
        "months": months,
        "beyond": beyond,
        "tiles": open_items[:4],
    }
