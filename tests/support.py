import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

from haushalt.bridge import FakeBridge
from haushalt.household import Household
from haushalt.ownlist import OwnList
from haushalt.store import Backup, Store


class SetClock:
    def __init__(self, moment: str = "2026-01-01T08:00") -> None:
        self.moment = datetime.fromisoformat(moment)

    def now(self) -> datetime:
        return self.moment

    def set(self, moment: str) -> None:
        if len(moment) == 10:
            moment += "T08:00"
        self.moment = datetime.fromisoformat(moment)


class Home:
    def __init__(self, folder: Path, moment: str = "2026-01-01T08:00") -> None:
        self.folder = folder
        self.clock = SetClock(moment)
        self.bridge = FakeBridge()
        self.icloud = folder / "icloud"
        self.icloud.mkdir(exist_ok=True)
        self.data = folder / "data" / "data.json"
        self.household = self.restart()

    def restart(self) -> Household:
        self.household = Household(
            Store(self.data), OwnList(self.bridge), Backup(self.icloud), self.clock
        )
        return self.household


def items(wall: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = [item for month in wall["months"] for item in month["items"]]
    beyond: list[dict[str, Any]] = wall["beyond"]
    return rows + beyond


def dues(wall: dict[str, Any], title: str | None = None) -> list[str]:
    return sorted(i["due"] for i in items(wall) if title in (None, i["title"]))


def day(text: str) -> date:
    return date.fromisoformat(text)


def own_items(home: Home) -> list[dict[str, Any]]:
    """The reminders in the tool's own list, as the phone would show them."""
    ours = json.loads(home.data.read_text("utf-8"))["list"]["id"]
    found: list[dict[str, Any]] = [i for i in home.bridge.items.values() if i["list"] == ours]
    return found


def open_items(home: Home, containing: str = "") -> list[dict[str, Any]]:
    """Open reminders; the monthly one only where it is asked for by name."""
    monthly = containing.startswith("Haushalt")
    return [
        i
        for i in own_items(home)
        if not i["completed"]
        and containing in i["title"]
        and i["title"].startswith("Haushalt läuft") == monthly
    ]


def tick_on_phone(item: dict[str, Any], at: str) -> None:
    item["completed"] = True
    item["completed_at"] = f"{at}T12:00"


DRAFTS: dict[str, dict[str, Any]] = {
    "maintenance": {
        "kind": "maintenance",
        "title": "Heizung warten",
        "note": "Keller",
        "first_due": "2026-02-01",
        "every": [1, "years"],
        "mode": "after_completion",
        "lead_days": 7,
    },
    "cancellation": {
        "kind": "cancellation",
        "title": "Stromvertrag",
        "note": "",
        "contract_end": "2026-12-31",
        "notice": [3, "months"],
        "renewal": [12, "months"],
        "lead_days": 42,
    },
}
