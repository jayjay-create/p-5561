"""The data file, its copy and what the wall reports."""

import json
import os
from pathlib import Path

import pytest

from haushalt.household import Maintenance
from haushalt.store import DataProblem
from support import Home, day, items, open_items, tick_on_phone


def add(home: Home, title: str = "Filter") -> None:
    home.household.add(Maintenance(title, "", day("2026-01-05"), (1, "years")))


def copy_of(home: Home) -> Path:
    return home.icloud / "haushalt" / "data.json"


def codes(home: Home) -> list[str]:
    return [p["code"] for p in home.household.wall()["problems"]]


def test_every_change_reaches_the_copy(tmp_path: Path) -> None:
    home = Home(tmp_path)
    add(home)
    home.household.run()
    assert copy_of(home).read_bytes() == home.data.read_bytes()
    entry_id = items(home.household.wall())[0]["ref"]["entry"]
    home.household.change(entry_id, Maintenance("Sieb", "", day("2026-01-05"), (1, "years")))
    home.household.run()
    assert "Sieb" in copy_of(home).read_text("utf-8")
    home.household.delete(entry_id)
    home.household.run()
    assert "Sieb" not in copy_of(home).read_text("utf-8")


def test_an_idle_run_writes_neither_file(tmp_path: Path) -> None:
    home = Home(tmp_path)
    add(home)
    home.household.run()
    home.household.run()
    before = home.data.stat().st_ino, copy_of(home).stat().st_ino
    home.household.run()
    assert (home.data.stat().st_ino, copy_of(home).stat().st_ino) == before


def test_missing_icloud_is_reported_and_never_created(tmp_path: Path) -> None:
    home = Home(tmp_path)
    home.icloud.rmdir()
    add(home)
    home.household.run()
    assert codes(home) == ["copy_failed"]
    assert not home.icloud.exists()
    home.icloud.mkdir()
    home.household.run()
    assert codes(home) == [] and copy_of(home).exists()


def test_failed_copy_is_reported(tmp_path: Path) -> None:
    home = Home(tmp_path)
    (home.icloud / "haushalt").write_text("in the way")
    add(home)
    home.household.run()
    assert codes(home) == ["copy_failed"]
    assert len(open_items(home, "Filter")) == 1


def test_missing_access_is_reported_and_the_copy_still_made(tmp_path: Path) -> None:
    home = Home(tmp_path)
    home.bridge.denied = True
    add(home)
    home.household.run()
    assert codes(home) == ["reminders_denied"]
    assert copy_of(home).exists()
    home.bridge.denied = False
    home.household.run()
    assert codes(home) == []


@pytest.mark.parametrize(
    "content",
    [
        b"{not json",
        b"",
        b"\xff\xfe",
        b"[]",
        b'{"schema": 2, "list": {"id": null}, "entries": {}, "reminders": {}}',
        b'{"schema": 1, "list": {"id": null}, "entries": {"e_1": {}}, "reminders": {}}',
    ],
)
def test_unreadable_data_is_reported_and_left_as_it_is(tmp_path: Path, content: bytes) -> None:
    home = Home(tmp_path)
    add(home)
    home.household.run()
    good_copy = copy_of(home).read_bytes()
    home.data.write_bytes(content)
    home.household.run()
    assert codes(home) == ["data_unreadable"]
    with pytest.raises(DataProblem):
        add(home)
    assert home.data.read_bytes() == content
    assert copy_of(home).read_bytes() == good_copy


def test_missing_data_file_does_not_overwrite_the_copy(tmp_path: Path) -> None:
    home = Home(tmp_path)
    add(home)
    home.household.run()
    good_copy = copy_of(home).read_bytes()
    home.data.unlink()
    home.restart().run()
    assert codes(home) == ["data_missing"]
    with pytest.raises(DataProblem):
        add(home)
    assert copy_of(home).read_bytes() == good_copy
    assert not home.data.exists()


def test_a_broken_write_leaves_the_old_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = Home(tmp_path)
    add(home)
    before = home.data.read_bytes()

    def fail(*_: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail)
    monkeypatch.setattr(os, "fsync", fail)
    with pytest.raises(OSError):
        add(home, "Zweiter")
    assert home.data.read_bytes() == before
    assert list(home.data.parent.iterdir()) == [home.data]


def test_run_never_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = Home(tmp_path)

    def broken(_: object) -> None:
        raise RuntimeError("helper gave nonsense")

    monkeypatch.setattr(home.bridge, "call", broken)
    home.household.run()
    assert codes(home) == ["run_failed"]


def test_ticked_occurrence_keeps_no_date_in_the_ledger(tmp_path: Path) -> None:
    home = Home(tmp_path)
    add(home)
    add(home, "Sieb")
    home.household.run()
    tick_on_phone(open_items(home, "Filter")[0], "2026-01-02")
    refs = {i["title"]: i["ref"] for i in items(home.household.wall())}
    home.household.tick((refs["Sieb"]["entry"], refs["Sieb"]["key"]))
    home.household.run()
    home.household.run()
    ledger = json.loads(home.data.read_text("utf-8"))["reminders"].values()
    settled = [r for r in ledger if r["state"] == "settled"]
    assert len(settled) == 2 and all(r["key"] is None for r in settled)


def test_a_completion_date_goes_once_no_repeat_counts_from_it(tmp_path: Path) -> None:
    home = Home(tmp_path)
    add(home)
    [item] = items(home.household.wall())
    entry_id = item["ref"]["entry"]
    home.household.tick((entry_id, item["ref"]["key"]))
    home.household.change(
        entry_id, Maintenance("Filter", "", day("2027-01-01"), (1, "years"), "fixed")
    )
    assert json.loads(home.data.read_text("utf-8"))["entries"][entry_id]["last_done"] is None
