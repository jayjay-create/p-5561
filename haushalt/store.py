"""The data file and its copy."""

import json
import os
import tempfile
from datetime import date, datetime
from pathlib import Path
from typing import Any

Data = dict[str, Any]
FOLDER = "haushalt"
UNITS = ("days", "weeks", "months", "years")


class DataProblem(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def empty_data() -> Data:
    return {"schema": 1, "list": {"id": None, "title": "Haushalt"}, "entries": {}, "reminders": {}}


def write_atomically(path: Path, content: bytes) -> None:
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    temporary = Path(name)
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _need(ok: bool) -> None:
    if not ok:
        raise ValueError("unexpected content")


def _span(value: Any) -> None:
    _need(isinstance(value, list) and len(value) == 2)
    _need(isinstance(value[0], int) and value[1] in UNITS)


def _check(data: Any) -> None:
    """Raise unless the content has the shape of schema 1."""
    _need(data["schema"] == 1)
    _need(data["list"]["id"] is None or isinstance(data["list"]["id"], str))
    for entry in data["entries"].values():
        _need(isinstance(entry["title"], str) and isinstance(entry["note"], str))
        _need(isinstance(entry["lead_days"], int))
        if entry["kind"] == "cancellation":
            _span(entry["notice"])
            if entry["renewal"] is not None:
                _span(entry["renewal"])
                _need(entry["renewal"][0] > 0)
            for text in [entry["contract_end"], entry["first_open"], *entry["decided"]]:
                date.fromisoformat(text)
            _need(isinstance(entry["ended"], bool))
        else:
            _need(entry["kind"] in ("maintenance", "inspection"))
            _span(entry["every"])
            _need(entry["every"][0] > 0 and entry["mode"] in ("after_completion", "fixed"))
            date.fromisoformat(entry["anchor"])
            date.fromisoformat(entry["due"])
            _need(entry["last_done"] is None or bool(date.fromisoformat(entry["last_done"])))
    for record in data["reminders"].values():
        _need(record["state"] in ("open", "complete", "settled", "remove"))
        _need(all(record[k] is None or isinstance(record[k], str) for k in ("entry", "key")))
        if record["missing_since"] is not None:
            datetime.fromisoformat(record["missing_since"])


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path

    def exists(self) -> bool:
        return self.path.exists()

    def load(self) -> Data:
        """The stored data; empty only where there is no file, never in place of a bad one."""
        try:
            if not self.path.exists():
                return empty_data()
            data: Data = json.loads(self.path.read_bytes().decode("utf-8"))
            _check(data)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
            raise DataProblem(
                "data_unreadable",
                f"Die Datendatei ist nicht lesbar: {self.path}. Sie bleibt unverändert.",
            ) from error
        return data

    def content(self) -> bytes:
        return self.path.read_bytes()

    def save(self, data: Data) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(data, ensure_ascii=False, indent=1)
        write_atomically(self.path, text.encode("utf-8"))


class Backup:
    """The copy in iCloud Drive. The iCloud root itself is never created."""

    def __init__(self, root: Path) -> None:
        self.path = root / FOLDER / "data.json"

    def copy(self, content: bytes) -> None:
        if self.path.exists() and self.path.read_bytes() == content:
            return
        self.path.parent.mkdir(exist_ok=True)
        write_atomically(self.path, content)

    def holds_entries(self) -> bool:
        try:
            return bool(json.loads(self.path.read_bytes())["entries"])
        except FileNotFoundError, NotADirectoryError:
            return False
        except OSError, ValueError, KeyError, TypeError:
            return True  # something is there that must not be overwritten unseen
