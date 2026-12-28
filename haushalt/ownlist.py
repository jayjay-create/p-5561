"""The tool's own list: the only holder of the bridge.

A reminder is own only if it is in the tool's list, carries the marker
``haushalt-tool://r/<rid>`` and ``<rid>`` is in the ledger. No operation here can name an
Apple item, a list or "all".
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from haushalt.bridge import Bridge, Message

LIST_TITLE = "Haushalt"
_MARKER = re.compile(r"haushalt-tool://r/(r_[0-9a-f]+)")


def marker(rid: str) -> str:
    return f"haushalt-tool://r/{rid}"


class BridgeError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Seen:
    item: str
    title: str
    notes: str
    due: datetime | None
    completed: bool
    completed_at: datetime | None
    duplicate: bool = False


@dataclass(frozen=True)
class Op:
    kind: str  # "create", "update", "complete" or "delete"
    rid: str
    title: str = ""
    notes: str = ""
    due: datetime | None = None


def _moment(text: str | None) -> datetime | None:
    return datetime.fromisoformat(text) if text else None


def _rid_of(item: Message) -> str | None:
    lines = str(item["notes"] or "").splitlines()
    places = [str(item["url"] or ""), lines[-1] if lines else ""]
    found = {match[1] for place in places if (match := _MARKER.fullmatch(place.strip()))}
    return found.pop() if len(found) == 1 else None


class OwnList:
    def __init__(self, bridge: Bridge) -> None:
        self._bridge = bridge
        self._seen: dict[str, Seen] = {}

    def _call(self, request: Message) -> dict[str, Any]:
        answer = self._bridge.call(request)
        if not answer.get("ok"):
            raise BridgeError(str(answer.get("error", "unknown")))
        return answer

    def ensure_list(self, known_id: str | None) -> str:
        return str(self._call({"op": "ensure_list", "id": known_id, "title": LIST_TITLE})["id"])

    def fetch(self, list_id: str, rids: Iterable[str]) -> dict[str, Seen]:
        known = set(rids)
        seen: dict[str, Seen] = {}
        for item in self._call({"op": "fetch", "list": list_id})["items"]:
            rid = _rid_of(item)
            if rid is None or rid not in known:
                continue
            found = Seen(
                item=item["item"],
                title=item["title"],
                notes=item["notes"] or "",
                due=_moment(item["due"]),
                completed=item["completed"],
                completed_at=_moment(item["completed_at"]),
            )
            if other := seen.get(rid):
                ticked = other if other.completed else found
                found = replace(ticked, duplicate=True)
            seen[rid] = found
        self._seen = seen
        return seen

    def apply(self, list_id: str, ops: list[Op]) -> tuple[set[str], str | None]:
        """Carry the operations out; returns what succeeded and the first failure."""
        done: set[str] = set()
        failure = None
        for op in ops:
            try:
                self._apply(list_id, op)
                done.add(op.rid)
            except BridgeError as error:
                failure = failure or error.code
        return done, failure

    def _apply(self, list_id: str, op: Op) -> None:
        seen = self._seen.get(op.rid)
        if seen and seen.duplicate:
            raise BridgeError("duplicate")
        if op.kind != "create" and seen is None:
            raise BridgeError("unknown_reminder")
        request: Message = {"list": list_id, "marker": marker(op.rid)}
        request["item"] = seen.item if seen and op.kind != "create" else None
        if op.kind == "delete":
            self._call(request | {"op": "remove"})
            return
        if op.kind == "complete" and seen:
            title, notes, due = seen.title, seen.notes, seen.due
        else:
            title, notes, due = op.title, op.notes, op.due
        self._call(
            request
            | {
                "op": "save",
                "title": title,
                "notes": notes,
                "url": marker(op.rid),
                "due": due.isoformat(timespec="minutes") if due else None,
                "completed": op.kind == "complete",
            }
        )
