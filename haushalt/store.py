"""The data file and its copy."""

import json
from pathlib import Path
from typing import Any

Data = dict[str, Any]


def empty_data() -> Data:
    return {"schema": 1, "list": {"id": None, "title": "Haushalt"}, "entries": {}, "reminders": {}}


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> Data:
        if not self.path.exists():
            return empty_data()
        data: Data = json.loads(self.path.read_text("utf-8"))
        return data

    def save(self, data: Data) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")


class Backup:
    def __init__(self, root: Path) -> None:
        self.root = root
