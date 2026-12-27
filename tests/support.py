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
    return [item for month in wall["months"] for item in month["items"]] + wall["beyond"]


def dues(wall: dict[str, Any], title: str | None = None) -> list[str]:
    return sorted(i["due"] for i in items(wall) if title in (None, i["title"]))


def day(text: str) -> date:
    return date.fromisoformat(text)
