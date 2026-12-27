"""At Bridge.call: the tool changes its own reminders and nothing else."""

import json
import random
from copy import deepcopy
from pathlib import Path
from typing import Any

from haushalt.bridge import FakeBridge
from haushalt.household import Cancellation, Maintenance
from support import Home, day, items, open_items, own_items, tick_on_phone

COPIED = "haushalt-tool://r/r_0123456789abcdef"


def item(list_id: str, title: str, marker: str = "") -> dict[str, Any]:
    return {
        "list": list_id,
        "title": title,
        "notes": f"Notiz\n{marker}" if marker else "",
        "url": marker,
        "due": "2026-01-01T09:00",
        "completed": False,
        "completed_at": None,
    }


def seed_foreign(home: Home) -> dict[str, Any]:
    """Lists and reminders of the user, some of them looking like the tool's."""
    home.bridge.lists |= {"private": "Privat", "lookalike": "Haushalt"}
    home.bridge.items |= {
        "f1": item("private", "Filter: fällig am 01.02.2026"),
        "f2": item("private", "Milch", COPIED),
        "f3": item("lookalike", "Haushalt läuft. Als Nächstes: Filter"),
        "f4": item("lookalike", "Strom", COPIED),
    }
    return deepcopy(home.bridge.items)


def foreign_unchanged(home: Home, seeded: dict[str, Any]) -> bool:
    return all(home.bridge.items.get(key) == value for key, value in seeded.items())


def add(home: Home, title: str = "Filter", due: str = "2026-01-05") -> str:
    before = {i["ref"]["entry"] for i in items(home.household.wall())}
    home.household.add(Maintenance(title, "", day(due), (1, "months")))
    [new] = {i["ref"]["entry"] for i in items(home.household.wall())} - before
    return str(new)


def own_list(home: Home) -> str:
    return str(json.loads(home.data.read_text("utf-8"))["list"]["id"])


class Crash(Exception):
    pass


def crash_at(home: Home, step: int) -> None:
    """Break the run at its `step`th writing call, before or after it took effect."""
    real = FakeBridge.call.__get__(home.bridge)
    count = 0

    def call(request: dict[str, Any]) -> dict[str, Any]:
        nonlocal count
        if request["op"] in ("save", "remove"):
            count += 1
            if count == step:
                if step % 2:
                    real(request)
                raise Crash
        return dict(real(request))

    home.bridge.call = call  # type: ignore[method-assign]


def test_foreign_reminders_survive_any_sequence(tmp_path: Path) -> None:
    for seed in range(60):
        folder = tmp_path / str(seed)
        folder.mkdir()
        pick = random.Random(seed)
        home = Home(folder)
        seeded = seed_foreign(home)
        home.household.run()
        # Unmarked and wrongly marked reminders that the user put into the tool's list.
        mine = own_list(home)
        home.bridge.items |= {
            "u1": item(mine, "Filter: fällig am 05.01.2026"),
            "u2": item(mine, "Selbst getippt", COPIED),
        }
        seeded |= deepcopy({k: home.bridge.items[k] for k in ("u1", "u2")})
        for _ in range(40):
            wall = items(home.household.wall())
            step = pick.choice(
                ["add", "change", "tick", "phone", "delete", "cancel", "crash", "deny", "later"]
            )
            if step == "add":
                add(home, pick.choice(["Filter", "Strom", "Selbst getippt"]), "2026-01-20")
            elif step == "change" and wall:
                entry = pick.choice(wall)
                if entry["kind"] == "maintenance":
                    draft = Maintenance("Filter", "x", day("2026-02-02"), (2, "weeks"))
                    home.household.change(entry["ref"]["entry"], draft)
            elif step == "tick" and wall:
                ref = pick.choice(wall)["ref"]
                home.household.tick((ref["entry"], ref["key"]))
            elif step == "phone":
                ours = [
                    value
                    for key, value in home.bridge.items.items()
                    if key not in seeded and not value["completed"]
                ]
                if ours:
                    tick_on_phone(pick.choice(ours), "2026-01-02")
            elif step == "delete" and wall:
                home.household.delete(pick.choice(wall)["ref"]["entry"])
            elif step == "cancel":
                home.household.add(
                    Cancellation("Strom", "", day("2026-06-30"), (1, "months"), (6, "months"))
                )
                cancellable = [i for i in items(home.household.wall()) if "cancel" in i["can"]]
                home.household.cancel(pick.choice(cancellable)["ref"]["entry"])
            elif step == "crash":
                crash_at(home, pick.randint(1, 3))
                home.household.run()
                del home.bridge.call  # type: ignore[misc]
                home.restart()
            elif step == "deny":
                home.bridge.denied = not home.bridge.denied
            else:
                home.clock.moment = home.clock.moment.replace(month=pick.randint(1, 12), day=15)
            home.household.run()
            assert foreign_unchanged(home, seeded), f"seed {seed}, step {step}"


def test_delete_removes_exactly_its_own_reminders(tmp_path: Path) -> None:
    home = Home(tmp_path)
    seeded = seed_foreign(home)
    filter_id = add(home)
    add(home, "Sieb")
    home.household.run()
    tick_on_phone(open_items(home, "Filter")[0], "2026-01-02")
    home.clock.set("2026-01-20")
    home.household.run()
    assert len([i for i in own_items(home) if i["title"].startswith("Filter")]) == 2
    keep = [i for i in own_items(home) if not i["title"].startswith("Filter")]
    home.household.delete(filter_id)
    home.household.run()
    assert own_items(home) == keep
    assert foreign_unchanged(home, seeded)


def test_a_lost_list_is_replaced_and_no_other_adopted(tmp_path: Path) -> None:
    home = Home(tmp_path)
    add(home)
    home.household.run()
    lost = own_list(home)
    marked = next(i for i in own_items(home) if i["title"].startswith("Filter"))
    home.bridge.lists = {"other": "Haushalt"}
    home.bridge.items = {"moved": marked | {"list": "other"}}
    before = deepcopy(home.bridge.items["moved"])
    home.household.run()
    assert own_list(home) not in (lost, "other")
    assert home.bridge.lists[own_list(home)] == "Haushalt"
    home.household.run()
    assert home.bridge.items["moved"] == before
    assert len(open_items(home, "Filter")) == 1


def test_two_reminders_with_one_marker_are_both_left_alone(tmp_path: Path) -> None:
    home = Home(tmp_path)
    entry_id = add(home)
    home.household.run()
    [original] = open_items(home, "Filter")
    home.bridge.items["copy"] = deepcopy(original)
    both = deepcopy([i for i in own_items(home) if i["url"] == original["url"]])
    home.household.change(entry_id, Maintenance("Neu", "", day("2026-01-05"), (1, "months")))
    home.household.run()
    assert [i for i in own_items(home) if i["url"] == original["url"]] == both
    [problem] = home.household.wall()["problems"]
    assert problem["code"] == "duplicate" and "Filter" in problem["text"]
    home.household.delete(entry_id)
    home.household.run()
    assert [i for i in own_items(home) if i["url"] == original["url"]] == both


def test_a_completed_one_of_two_counts_as_tick(tmp_path: Path) -> None:
    home = Home(tmp_path)
    add(home)
    home.household.run()
    [original] = open_items(home, "Filter")
    home.bridge.items["copy"] = deepcopy(original)
    tick_on_phone(home.bridge.items["copy"], "2026-01-03")
    home.household.run()
    assert [i["due"] for i in items(home.household.wall())] == ["2026-02-03"]
    assert not original["completed"]


def test_a_crash_between_saving_and_applying_makes_no_duplicate(tmp_path: Path) -> None:
    for step in (1, 2):  # 1: the reminder is written, then the crash; 2: the crash comes first
        folder = tmp_path / str(step)
        folder.mkdir()
        home = Home(folder)
        add(home)
        add(home, "Sieb")
        crash_at(home, step)
        home.household.run()
        del home.bridge.call  # type: ignore[misc]
        home.restart()
        for _ in range(3):
            home.household.run()
        titles = sorted(i["title"].split(".")[0].split(":")[0] for i in own_items(home))
        assert titles == ["Filter", "Haushalt läuft", "Sieb"]


def test_deleted_on_the_phone_is_made_again_after_two_runs(tmp_path: Path) -> None:
    home = Home(tmp_path)
    add(home)
    home.household.run()
    marker = open_items(home, "Filter")[0]["url"]
    home.bridge.items = {k: v for k, v in home.bridge.items.items() if v["url"] != marker}
    home.household.run()
    assert open_items(home, "Filter") == []
    home.household.run()
    [again] = open_items(home, "Filter")
    assert again["url"] == marker
    assert [i["due"] for i in items(home.household.wall())] == ["2026-01-05"]


def test_stand_in_refuses_a_wrong_list_or_marker(tmp_path: Path) -> None:
    bridge = FakeBridge(tmp_path / "reminders.json")
    bridge.lists |= {"private": "Privat"}
    bridge.items |= {"f": item("private", "Milch")}
    mine = bridge.call({"op": "ensure_list", "id": None, "title": "Haushalt"})["id"]
    request = {"op": "remove", "list": mine, "item": "f", "marker": COPIED}
    assert bridge.call(request) == {"ok": False, "error": "mismatch"}
    assert bridge.call(request | {"list": "private"}) == {"ok": False, "error": "mismatch"}
    state = json.loads((tmp_path / "reminders.json").read_text("utf-8"))
    assert state["items"]["f"] == item("private", "Milch")
