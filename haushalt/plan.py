"""What is open, what a tick does and what the wall shows. Pure."""

from collections.abc import Iterator
from datetime import date, datetime, time, timedelta
from itertools import count
from secrets import token_hex
from typing import Any

from haushalt.dates import notify_day, shift
from haushalt.ownlist import Op, Seen, marker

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
        "text": entry["title"],
        "day": due.day,
        "tone": tone(due, today),
        "label": countdown(entry, due, today),
        "can": can,
    }


def _dated(item: dict[str, Any]) -> str:
    return f"{item['due_text']} {item['title']}"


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
            item["text"] = f"{entry['title']} (entschieden)"
            decided.append(item)
    open_items.sort(key=lambda item: (item["due"], item["title"].casefold()))

    first = today.replace(day=1)
    months = []
    for offset in range(12):
        start = shift(first, offset, "months")
        following = shift(first, offset + 1, "months")
        low = date.min if offset == 0 else start
        inside = [i for i in open_items if low.isoformat() <= i["due"] < following.isoformat()]
        if offset == 0:
            # What is overdue from earlier months sits at the start of the first row.
            inside = [
                i if i["due"] >= start.isoformat() else i | {"day": 1, "text": _dated(i)}
                for i in inside
            ]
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
    beyond = [
        i | {"text": f"{i['text']} ({date.fromisoformat(i['due']):%d.%m.%Y})"}
        for i in open_items
        if i["due"] >= end_of_window
    ] + decided
    return {
        "empty": not open_items and not decided,
        "months": months,
        "beyond": beyond,
        "tiles": open_items[:4],
    }


Data = dict[str, Any]
CREATE_AHEAD = timedelta(days=14)
HEARTBEAT = "heartbeat/"


def release(record: dict[str, Any], state: str) -> None:
    """Move a record out of "open". A ticked or removed occurrence keeps no date."""
    record["state"] = state
    record["missing_since"] = None
    if state == "remove":
        record["entry"] = record["key"] = None
    elif record["entry"] is not None:
        record["key"] = None


def release_entry(data: Data, entry_id: str, state: str, key: str | None = None) -> None:
    for record in data["reminders"].values():
        if record["entry"] == entry_id and (key is None or record["key"] == key):
            if record["state"] == "open" or state == "remove":
                release(record, state)


def open_occurrences(data: Data, today: date) -> dict[tuple[str, str], date]:
    return {
        (entry_id, key): due
        for entry_id, entry in data["entries"].items()
        for key, due in occurrences(entry, today)
    }


def _ring_at(day: date, now: datetime) -> datetime:
    """09:00 of the day, or in two minutes where that has passed."""
    at = datetime.combine(day, time(9))
    if at > now:
        return at
    soon = (now + timedelta(minutes=2)).replace(second=0, microsecond=0)
    return min(soon, datetime.combine(now.date(), time(23, 59)))


def _title(entry: Entry, due: date) -> str:
    wording = {"maintenance": "fällig am", "inspection": "Prüftermin am"}
    return f"{entry['title']}: {wording.get(entry['kind'], 'kündigen bis')} {due:%d.%m.%Y}"


def _notes(text: str, rid: str) -> str:
    return f"{text}\n{marker(rid)}" if text else marker(rid)


def _monthly_text(data: Data, today: date) -> str:
    upcoming = sorted(
        (due, data["entries"][entry_id]["title"])
        for (entry_id, _), due in open_occurrences(data, today).items()
    )
    if not upcoming:
        return "Haushalt läuft. Noch ist nichts eingetragen."
    names = ", ".join(f"{title} ({due:%d.%m.})" for due, title in upcoming[:3])
    return f"Haushalt läuft. Als Nächstes: {names}"


def _take_ticks(data: Data, seen: dict[str, Seen], today: date) -> None:
    for rid, found in seen.items():
        record = data["reminders"].get(rid)
        if not record or not found.completed or record["state"] not in ("open", "complete"):
            continue
        entry = data["entries"].get(record["entry"])
        if record["state"] == "open" and entry:
            done = found.completed_at.date() if found.completed_at else today
            tick(entry, record["key"], done, today)
        release(record, "settled")


def _new_record(data: Data, entry_id: str | None, key: str) -> str:
    rid = f"r_{token_hex(16)}"
    data["reminders"][rid] = {"entry": entry_id, "key": key, "state": "open", "missing_since": None}
    return rid


def reconcile(data: Data, seen: dict[str, Seen], now: datetime) -> list[Op]:
    """Bring the ledger up to date with what was seen and say what has to be done in the list."""
    today = now.date()
    records = data["reminders"]
    _take_ticks(data, seen, today)
    wanted = open_occurrences(data, today)
    new: set[str] = set()

    month = f"{HEARTBEAT}{today:%Y-%m}"
    for rid, record in list(records.items()):
        if record["entry"] is None and record["state"] != "remove" and record["key"] != month:
            if record["state"] == "settled":
                del records[rid]
            else:
                release(record, "complete")
    if month not in [record["key"] for record in records.values()]:
        new.add(_new_record(data, None, month))

    held = set()
    for record in records.values():
        if record["state"] == "open" and record["entry"] is not None:
            occurrence = (record["entry"], record["key"])
            if occurrence in wanted:
                held.add(occurrence)
            else:
                release(record, "remove")
    for (entry_id, key), due in wanted.items():
        lead = timedelta(days=data["entries"][entry_id]["lead_days"])
        if (entry_id, key) not in held and today >= due - lead - CREATE_AHEAD:
            new.add(_new_record(data, entry_id, key))

    ops = []
    for rid, record in list(records.items()):
        found = seen.get(rid)
        if found and found.duplicate:
            continue
        if record["state"] == "open":
            op = _open_op(data, rid, record, found, wanted, rid in new, now)
            if op:
                ops.append(op)
        elif record["state"] == "complete":
            if found is None or found.completed:
                release(record, "settled")
            else:
                ops.append(Op("complete", rid))
        elif record["state"] == "remove":
            if found is None:
                del records[rid]
            else:
                ops.append(Op("delete", rid))
    return ops


def _open_op(
    data: Data,
    rid: str,
    record: dict[str, Any],
    found: Seen | None,
    wanted: dict[tuple[str, str], date],
    is_new: bool,
    now: datetime,
) -> Op | None:
    today = now.date()
    if found is None and not is_new and record["missing_since"] is None:
        # Gone without a tick: make it again only if it is still gone on the next run.
        record["missing_since"] = now.isoformat(timespec="seconds")
        return None
    if found is not None:
        record["missing_since"] = None
    if record["entry"] is None:
        if found is not None:
            return None
        text = _monthly_text(data, today)
        return Op("create", rid, text, _notes("", rid), _ring_at(today, now))
    entry = data["entries"][record["entry"]]
    due = wanted[record["entry"], record["key"]]
    title, notes = _title(entry, due), _notes(entry["note"], rid)
    day = notify_day(due, entry["lead_days"], today)
    if found is None:
        return Op("create", rid, title, notes, _ring_at(day, now))
    moved = found.due is None or found.due.date() != day
    if not moved and found.title == title and found.notes.strip() == notes.strip():
        return None
    ring = _ring_at(day, now) if moved else found.due
    return Op("update", rid, title, notes, ring)
