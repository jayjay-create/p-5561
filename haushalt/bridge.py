"""The boundary to Apple Reminders, and the stand-in for it.

A bridge takes one request and returns one answer, both plain JSON:

- ``request_access``                          -> ``granted``
- ``ensure_list`` (``id`` or None, ``title``) -> ``id``
- ``fetch`` (``list``)                        -> ``items``
- ``save`` (``list``, ``item`` or None, ``marker``, ``title``, ``notes``, ``url``,
  ``due``, ``completed``)                     -> ``item``
- ``remove`` (``list``, ``item``, ``marker``)

A failure is ``{"ok": False, "error": ...}``. ``save`` and ``remove`` act only on an item
that is in the named list and carries the named marker.
"""

import json
from pathlib import Path
from typing import Any, Protocol
from uuid import uuid4

Message = dict[str, Any]


class Bridge(Protocol):
    def call(self, request: Message) -> Message: ...


class FakeBridge:
    """Reminders in memory, or in a file so they can be read and ticked from outside."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self.denied = False
        self.lists: dict[str, str] = {}
        self.items: dict[str, Message] = {}

    def call(self, request: Message) -> Message:
        if self.path and self.path.exists():
            state = json.loads(self.path.read_text("utf-8"))
            self.lists, self.items = state["lists"], state["items"]
            self.denied = state["denied"]
        answer = self._answer(request)
        if self.path:
            state = {"denied": self.denied, "lists": self.lists, "items": self.items}
            self.path.write_text(json.dumps(state, ensure_ascii=False, indent=1), "utf-8")
        return answer

    def _answer(self, request: Message) -> Message:
        op = request["op"]
        if op == "request_access":
            return {"ok": True, "granted": not self.denied}
        if self.denied:
            return {"ok": False, "error": "denied"}
        if op == "ensure_list":
            list_id = request["id"]
            if list_id not in self.lists:
                list_id = f"list-{uuid4().hex}"
                self.lists[list_id] = request["title"]
            return {"ok": True, "id": list_id}
        if request["list"] not in self.lists:
            return {"ok": False, "error": "no_list"}
        if op == "fetch":
            found = [
                {"item": item_id, **item}
                for item_id, item in self.items.items()
                if item["list"] == request["list"]
            ]
            return {
                "ok": True,
                "items": [{k: v for k, v in i.items() if k != "list"} for i in found],
            }
        item_id = request["item"]
        if item_id is not None and not self._is_marked(item_id, request):
            return {"ok": False, "error": "mismatch"}
        if op == "remove" and item_id is not None:
            del self.items[item_id]
            return {"ok": True}
        if op == "save":
            item_id = item_id or f"item-{uuid4().hex}"
            before = self.items.get(item_id, {})
            fields = ("list", "title", "notes", "url", "due", "completed")
            item = {key: request[key] for key in fields}
            done_at = before.get("completed_at")
            if item["completed"] and not before.get("completed"):
                done_at = None
            item["completed_at"] = done_at
            self.items[item_id] = item
            return {"ok": True, "item": item_id}
        return {"ok": False, "error": "unknown_request"}

    def _is_marked(self, item_id: str, request: Message) -> bool:
        item = self.items.get(item_id)
        if not item or item["list"] != request["list"]:
            return False
        lines = item["notes"].splitlines()
        return request["marker"] in (item["url"], lines[-1] if lines else None)
