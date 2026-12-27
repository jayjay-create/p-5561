"""Date rules, seen through Household with a set clock."""

from pathlib import Path

from haushalt.household import Cancellation, Maintenance
from support import Home, day, dues, items


def tick_first(home: Home) -> None:
    ref = items(home.household.wall())[0]["ref"]
    home.household.tick((ref["entry"], ref["key"]))


def test_after_completion_is_due_at_completion_plus_interval(tmp_path: Path) -> None:
    home = Home(tmp_path, "2026-01-01T08:00")
    home.household.add(Maintenance("Filter", "", day("2026-02-01"), (3, "months")))
    home.clock.set("2026-02-10")
    tick_first(home)
    assert dues(home.household.wall()) == ["2026-05-10"]


def test_fixed_stays_on_anchor_and_does_not_drift(tmp_path: Path) -> None:
    home = Home(tmp_path, "2026-01-01T08:00")
    home.household.add(Maintenance("Abschlag", "", day("2026-01-31"), (1, "months"), "fixed"))
    seen = []
    for _ in range(4):
        seen.append(dues(home.household.wall())[0])
        tick_first(home)
    assert seen == ["2026-01-31", "2026-02-28", "2026-03-31", "2026-04-30"]


def test_fixed_rhythm_is_counted_from_the_anchor(tmp_path: Path) -> None:
    home = Home(tmp_path, "2026-01-01T08:00")
    home.household.add(Maintenance("Abschlag", "", day("2026-01-30"), (1, "months"), "fixed"))
    seen = []
    for _ in range(4):
        seen.append(dues(home.household.wall())[0])
        tick_first(home)
    assert seen == ["2026-01-30", "2026-02-28", "2026-03-30", "2026-04-30"]


def test_fixed_skips_dates_passed_at_completion(tmp_path: Path) -> None:
    home = Home(tmp_path, "2026-01-01T08:00")
    home.household.add(Maintenance("Abschlag", "", day("2026-01-15"), (1, "months"), "fixed"))
    home.clock.set("2026-03-20")
    tick_first(home)
    assert dues(home.household.wall()) == ["2026-04-15"]


def test_cancellation_deadline_is_term_end_minus_notice(tmp_path: Path) -> None:
    home = Home(tmp_path, "2026-01-01T08:00")
    draft = Cancellation("Strom", "", day("2026-09-30"), (1, "months"), (12, "months"))
    assert home.household.preview(draft)["due"] == "2026-08-31"
    home.household.add(draft)
    assert dues(home.household.wall()) == ["2026-08-31"]
    assert dues(home.household.wall()) == ["2026-08-31"]


def test_preview_saves_nothing(tmp_path: Path) -> None:
    home = Home(tmp_path)
    draft = Cancellation("Strom", "", day("2026-12-31"), (3, "months"), None)
    assert home.household.preview(draft)["due"] == "2026-09-30"
    assert home.household.wall()["empty"] is True
    assert not home.data.exists()


def test_missed_deadlines_are_each_kept_and_the_next_is_held(tmp_path: Path) -> None:
    home = Home(tmp_path, "2026-01-01T08:00")
    home.household.add(Cancellation("Strom", "", day("2026-06-30"), (1, "months"), (6, "months")))
    home.clock.set("2026-12-15")
    wall = home.household.wall()
    assert dues(wall) == ["2026-05-31", "2026-11-30", "2027-05-31"]
    assert [i["label"] for i in items(wall) if i["due"] < "2026-12-15"] == ["Frist verpasst"] * 2


def test_tick_decides_only_that_term(tmp_path: Path) -> None:
    home = Home(tmp_path, "2026-01-01T08:00")
    home.household.add(Cancellation("Strom", "", day("2026-06-30"), (1, "months"), (6, "months")))
    home.clock.set("2026-12-15")
    refs = {i["due"]: i["ref"] for i in items(home.household.wall())}
    upcoming = refs["2027-05-31"]
    home.household.tick((upcoming["entry"], upcoming["key"]))
    assert dues(home.household.wall()) == ["2026-05-31", "2026-11-30", "2027-11-30"]
    newer_missed = refs["2026-11-30"]
    home.household.tick((newer_missed["entry"], newer_missed["key"]))
    assert dues(home.household.wall()) == ["2026-05-31", "2027-11-30"]


def test_stale_and_repeated_ticks_do_nothing(tmp_path: Path) -> None:
    home = Home(tmp_path, "2026-01-01T08:00")
    home.household.add(Maintenance("Abschlag", "", day("2026-01-31"), (1, "months"), "fixed"))
    ref = items(home.household.wall())[0]["ref"]
    home.household.tick((ref["entry"], ref["key"]))
    home.household.tick((ref["entry"], ref["key"]))
    home.household.tick(("e_nothing", ref["key"]))
    assert dues(home.household.wall()) == ["2026-02-28"]


def test_cancelled_ends_the_entry(tmp_path: Path) -> None:
    home = Home(tmp_path, "2026-01-01T08:00")
    home.household.add(Cancellation("Strom", "", day("2026-06-30"), (1, "months"), (6, "months")))
    entry = items(home.household.wall())[0]["ref"]["entry"]
    home.household.cancel(entry)
    home.clock.set("2027-12-15")
    wall = home.household.wall()
    assert items(wall) == [] and wall["empty"] is True
