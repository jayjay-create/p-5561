"""When reminders notify, what a tick does to them, and the monthly reminder."""

from datetime import timedelta
from pathlib import Path

from haushalt.household import Cancellation, Inspection, Maintenance
from support import Home, day, dues, items, open_items, own_items, tick_on_phone


def notify_days(home: Home, title: str, start: str, days: int) -> list[str]:
    """Run once every morning and collect the days a reminder of the entry rings."""
    home.clock.set(start)
    rung = []
    for _ in range(days):
        home.household.run()
        today = home.clock.now().date().isoformat()
        rung += [today for i in open_items(home, title) if i["due"][:10] == today]
        home.clock.moment += timedelta(days=1)
    return rung


def test_notifies_at_lead_then_weekly_then_daily_and_afterwards(tmp_path: Path) -> None:
    home = Home(tmp_path)
    home.household.add(Inspection("TÜV", "", day("2026-03-01"), (2, "years")))
    assert notify_days(home, "TÜV", "2026-01-15", 49) == [
        "2026-02-01",
        "2026-02-08",
        "2026-02-15",
        *[f"2026-02-{d}" for d in range(22, 29)],
        "2026-03-01",
        "2026-03-02",
        "2026-03-03",
        "2026-03-04",
    ]


def test_daily_from_the_lead_where_it_is_under_a_week(tmp_path: Path) -> None:
    home = Home(tmp_path)
    home.household.add(Maintenance("Filter", "", day("2026-02-10"), (1, "years"), lead_days=3))
    assert notify_days(home, "Filter", "2026-02-01", 11) == [
        "2026-02-07",
        "2026-02-08",
        "2026-02-09",
        "2026-02-10",
        "2026-02-11",
    ]


def test_reminder_names_the_real_date_and_rings_at_nine(tmp_path: Path) -> None:
    home = Home(tmp_path)
    home.household.add(Cancellation("Strom", "Nr. 5", day("2026-09-30"), (1, "months"), None))
    home.clock.set("2026-07-19T12:00")
    home.household.run()
    [item] = open_items(home, "Strom")
    assert item["title"] == "Strom: kündigen bis 31.08.2026"
    assert item["due"] == "2026-07-20T09:00"
    assert item["notes"].splitlines()[:1] == ["Nr. 5"]
    assert item["notes"].splitlines()[-1] == item["url"]
    home.clock.set("2026-07-20T15:00")
    item["due"] = "2026-07-13T09:00"  # the Mac was off: the date on the phone is past
    home.household.run()
    assert open_items(home, "Strom")[0]["due"] == "2026-07-20T15:02"


def test_reminder_is_created_at_most_14_days_before_the_first_ring(tmp_path: Path) -> None:
    home = Home(tmp_path)
    home.household.add(Maintenance("Filter", "", day("2026-03-01"), (1, "years")))
    home.clock.set("2026-02-07")
    home.household.run()
    assert open_items(home, "Filter") == []
    home.clock.set("2026-02-08")
    home.household.run()
    assert len(open_items(home, "Filter")) == 1


def test_tick_made_while_the_tool_was_off_counts_from_completion(tmp_path: Path) -> None:
    home = Home(tmp_path, "2026-02-25T08:00")
    home.household.add(Maintenance("Filter", "", day("2026-03-01"), (1, "months")))
    home.household.run()
    tick_on_phone(open_items(home, "Filter")[0], "2026-02-27")
    home.clock.set("2026-03-20")
    home.restart().run()
    assert dues(home.household.wall()) == ["2026-03-27"]
    [item] = open_items(home, "Filter")
    assert item["title"] == "Filter: fällig am 27.03.2026"


def test_ticked_in_the_browser_completes_the_reminder(tmp_path: Path) -> None:
    home = Home(tmp_path, "2026-02-25T08:00")
    home.household.add(Maintenance("Filter", "", day("2026-03-01"), (1, "years")))
    home.household.run()
    ref = items(home.household.wall())[0]["ref"]
    home.household.tick((ref["entry"], ref["key"]))
    home.household.run()
    home.household.run()
    assert open_items(home, "Filter") == []
    assert [i["completed"] for i in own_items(home) if i["title"].startswith("Filter")] == [True]
    assert dues(home.household.wall()) == ["2027-02-25"]


def test_cancelled_completes_the_open_reminders(tmp_path: Path) -> None:
    home = Home(tmp_path)
    home.household.add(Cancellation("Strom", "", day("2026-06-30"), (1, "months"), (6, "months")))
    home.clock.set("2026-12-15")
    home.household.run()
    assert len(open_items(home, "Strom")) == 2  # the third is not yet within reach
    home.household.cancel(items(home.household.wall())[0]["ref"]["entry"])
    home.household.run()
    assert [i["completed"] for i in own_items(home) if i["title"].startswith("Strom:")] == [
        True,
        True,
    ]


def test_every_missed_deadline_has_its_own_reminder(tmp_path: Path) -> None:
    home = Home(tmp_path)
    home.household.add(Cancellation("Strom", "", day("2026-06-30"), (1, "months"), (6, "months")))
    home.clock.set("2026-12-15")
    home.household.run()
    titles = sorted(i["title"] for i in open_items(home, "Strom"))
    assert titles == [
        "Strom: kündigen bis 30.11.2026",
        "Strom: kündigen bis 31.05.2026",
    ]


def test_first_run_of_a_month_creates_one_reminder_with_the_next_three(tmp_path: Path) -> None:
    home = Home(tmp_path)
    for title, due in [
        ("A", "2026-09-01"),
        ("D", "2026-03-01"),
        ("B", "2026-05-01"),
        ("C", "2026-04-01"),
    ]:
        home.household.add(Maintenance(title, "", day(due), (1, "years")))
    home.household.run()
    home.household.run()
    home.clock.set("2026-01-20")
    home.household.run()
    [monthly] = open_items(home, "Haushalt läuft")
    assert monthly["title"] == ("Haushalt läuft. Als Nächstes: D (01.03.), C (01.04.), B (01.05.)")
    assert monthly["due"] == "2026-01-01T09:00"
    home.clock.set("2026-02-01")
    home.household.run()
    home.household.run()
    [later] = open_items(home, "Haushalt läuft")
    assert later["due"] == "2026-02-01T09:00"
    assert len([i for i in own_items(home) if "läuft" in i["title"]]) == 2


def test_monthly_reminder_ticked_on_the_phone_is_not_made_again(tmp_path: Path) -> None:
    home = Home(tmp_path)
    home.household.run()
    tick_on_phone(open_items(home, "Haushalt läuft")[0], "2026-01-02")
    for _ in range(3):
        home.household.run()
    assert len(own_items(home)) == 1


def test_change_replaces_the_reminder_and_keeps_an_unchanged_rhythm(tmp_path: Path) -> None:
    home = Home(tmp_path, "2026-02-25T08:00")
    home.household.add(Maintenance("Filter", "", day("2026-01-30"), (1, "months"), "fixed"))
    entry_id = items(home.household.wall())[0]["ref"]["entry"]
    home.household.tick((entry_id, "2026-01-30"))
    home.household.run()
    home.household.change(
        entry_id, Maintenance("Sieb", "", day("2026-02-28"), (1, "months"), "fixed")
    )
    home.household.run()
    assert [i["title"] for i in open_items(home, ":")] == ["Sieb: fällig am 28.02.2026"]
    home.household.tick((entry_id, "2026-02-28"))
    assert dues(home.household.wall()) == ["2026-03-30"]
    home.household.change(
        entry_id, Maintenance("Sieb", "", day("2026-04-15"), (1, "months"), "fixed")
    )
    home.clock.set("2026-04-09")
    home.household.run()
    assert dues(home.household.wall()) == ["2026-04-15"]
    assert [i["title"] for i in open_items(home, ":")] == ["Sieb: fällig am 15.04.2026"]


def test_changing_a_cancellation_keeps_the_missed_deadlines(tmp_path: Path) -> None:
    home = Home(tmp_path)
    draft = Cancellation("Strom", "", day("2026-06-30"), (1, "months"), (6, "months"))
    home.household.add(draft)
    entry_id = items(home.household.wall())[0]["ref"]["entry"]
    home.clock.set("2026-12-15")
    home.household.change(
        entry_id, Cancellation("Gas", "", draft.contract_end, (1, "months"), (6, "months"))
    )
    assert dues(home.household.wall()) == ["2026-05-31", "2026-11-30", "2027-05-31"]
    home.household.change(
        entry_id, Cancellation("Gas", "", draft.contract_end, (2, "months"), (6, "months"))
    )
    assert dues(home.household.wall()) == ["2026-04-30", "2026-10-31", "2027-04-30"]
