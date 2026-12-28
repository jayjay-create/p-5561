"""The page in a real browser, against the file-backed stand-in."""

import json
import re
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from playwright.sync_api import FloatRect, Locator, Page, expect

from haushalt.bridge import FakeBridge
from haushalt.household import Cancellation, Inspection, Maintenance
from haushalt.web import make_server
from support import Home, day, tick_on_phone

RED, YELLOW, SURFACE = "rgb(229, 72, 77)", "rgb(242, 179, 61)", "rgb(38, 46, 58)"


class Site(Home):
    url = ""


@pytest.fixture
def site(tmp_path: Path, page: Page) -> Iterator[Site]:
    home = Site(tmp_path, "2026-01-10T08:00")
    home.bridge = FakeBridge(tmp_path / "reminders.json")
    home.restart()
    server = make_server(home.household, 0, home.household.run)
    thread = threading.Thread(target=server.serve_forever, args=(0.05,))
    thread.start()
    home.url = f"http://127.0.0.1:{server.server_port}/"
    page.set_default_timeout(3000)
    expect.set_options(timeout=3000)
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    yield home
    server.shutdown()
    server.server_close()
    thread.join()
    assert errors == []


def maintenance(site: Site, title: str, due: str, lead: int = 7) -> None:
    site.household.add(Maintenance(title, "", day(due), (1, "years"), lead_days=lead))


def chip(page: Page, title: str) -> Locator:
    return page.locator("#planner .chip, #beyond .chip").filter(has_text=title)


def panel(page: Page) -> Locator:
    return page.locator("#panel")


def button(page: Page, name: str) -> Locator:
    return page.get_by_role("button", name=name, exact=True)


def row(page: Page, month: str) -> Locator:
    return page.locator("#planner .row").filter(has_text=month)


def test_first_entry_from_the_empty_page(site: Site, page: Page) -> None:
    page.goto(site.url)
    expect(page.get_by_role("heading", name="Was ansteht")).to_be_visible()
    button(page, "Ersten Eintrag anlegen").click()
    page.get_by_label("Name", exact=True).fill("Heizung warten")
    page.get_by_label("Termin", exact=True).fill("2026-03-17")
    page.get_by_label("Notiz", exact=True).fill("Keller")
    button(page, "Speichern").click()
    expect(panel(page)).to_be_hidden()
    expect(row(page, "März 2026").locator(".chip")).to_contain_text("Heizung warten")
    expect(chip(page, "Heizung warten")).to_have_count(1)
    expect(chip(page, "Heizung warten")).to_have_attribute("data-day", "17")
    expect(button(page, "Ersten Eintrag anlegen")).to_be_hidden()
    expect(button(page, "Neuer Eintrag")).to_be_visible()
    expect(page.locator("#planner .row")).to_have_count(12)
    expect(page.locator("#days span")).to_have_count(31)
    expect(page.locator("#legend")).to_contain_text("überfällig")


def test_the_form_shows_the_cancellation_deadline_before_saving(site: Site, page: Page) -> None:
    page.goto(site.url)
    button(page, "Ersten Eintrag anlegen").click()
    page.get_by_label("Art", exact=True).select_option(label="Kündigungsfrist")
    page.get_by_label("Vertragsende").fill("2026-12-31")
    page.get_by_label("Kündigungsfrist", exact=True).fill("3")
    expect(page.locator("#preview")).to_contain_text("Kündigen bis 30.09.2026")
    expect(page.get_by_label("Vorlauf in Tagen")).to_have_value("42")
    assert not site.data.exists()


def test_the_panel_holds_every_field(site: Site, page: Page) -> None:
    site.household.add(
        Cancellation("Strom", "Nr. 5", day("2026-12-31"), (3, "weeks"), (2, "years"), 30)
    )
    site.household.add(Cancellation("Studio", "", day("2026-11-30"), (2, "days"), None, 14))
    site.household.add(Inspection("TÜV", "Auto", day("2026-04-02"), (3, "weeks"), "fixed", 21))
    page.goto(site.url)
    chip(page, "Strom").click()
    expect(panel(page).get_by_role("heading")).to_have_text("Strom")
    expect(panel(page)).to_contain_text("Kündigungsfrist")
    expect(panel(page)).to_contain_text("in 334 Tagen")
    for label, value in [
        ("Name", "Strom"),
        ("Notiz", "Nr. 5"),
        ("Vertragsende", "2026-12-31"),
        ("Kündigungsfrist", "3"),
        ("Einheit der Kündigungsfrist", "weeks"),
        ("Verlängerung um", "2"),
        ("Einheit der Verlängerung", "years"),
        ("Vorlauf in Tagen", "30"),
    ]:
        expect(page.get_by_label(label, exact=True)).to_have_value(value)
    expect(page.get_by_label("Verlängert sich")).to_be_checked()
    expect(button(page, "Gekündigt")).to_be_visible()
    page.keyboard.press("Escape")
    expect(panel(page)).to_be_hidden()
    chip(page, "Studio").click()
    expect(panel(page).get_by_role("heading")).to_have_text("Studio")
    expect(page.get_by_label("Verlängert sich")).not_to_be_checked()
    page.keyboard.press("Escape")
    chip(page, "TÜV").click()
    for label, value in [
        ("Name", "TÜV"),
        ("Notiz", "Auto"),
        ("Termin", "2026-04-02"),
        ("Wiederholt sich alle", "3"),
        ("Einheit der Wiederholung", "weeks"),
        ("Zählweise", "fixed"),
        ("Vorlauf in Tagen", "21"),
    ]:
        expect(page.get_by_label(label, exact=True)).to_have_value(value)
    expect(button(page, "Gekündigt")).to_be_hidden()
    button(page, "Schließen").click()
    expect(panel(page)).to_be_hidden()


def test_tick_change_cancel_and_delete(site: Site, page: Page) -> None:
    maintenance(site, "Filter", "2026-01-12")
    site.household.add(Cancellation("Strom", "", day("2026-12-31"), (3, "months"), None))
    page.goto(site.url)
    chip(page, "Filter").click()
    button(page, "Abhaken").click()
    expect(row(page, "Januar 2027")).to_have_count(0)
    expect(page.locator("#beyond .chip")).to_contain_text("Filter (10.01.2027)")
    chip(page, "Filter").click()
    page.get_by_label("Name", exact=True).fill("Sieb")
    page.get_by_label("Termin", exact=True).fill("2026-05-05")
    button(page, "Speichern").click()
    expect(row(page, "Mai 2026").locator(".chip")).to_contain_text("Sieb")
    page.once("dialog", lambda dialog: dialog.dismiss())
    chip(page, "Strom").click()
    button(page, "Gekündigt").click()
    expect(chip(page, "Strom")).to_have_count(1)
    page.once("dialog", lambda dialog: dialog.accept())
    button(page, "Gekündigt").click()
    expect(chip(page, "Strom")).to_have_count(0)
    chip(page, "Sieb").click()
    page.once("dialog", lambda dialog: dialog.accept())
    button(page, "Löschen").click()
    expect(chip(page, "Sieb")).to_have_count(0)
    expect(button(page, "Ersten Eintrag anlegen")).to_be_visible()


def test_overdue_is_red_and_14_days_or_less_yellow(site: Site, page: Page) -> None:
    for title, due in [
        ("Gestern", "2026-01-09"),
        ("Heute", "2026-01-10"),
        ("Vierzehn", "2026-01-24"),
        ("Fünfzehn", "2026-01-25"),
        ("Alt", "2025-11-30"),
    ]:
        maintenance(site, title, due)
    page.goto(site.url)
    expect(chip(page, "Gestern")).to_have_css("background-color", RED)
    expect(chip(page, "Heute")).to_have_css("background-color", YELLOW)
    expect(chip(page, "Vierzehn")).to_have_css("background-color", YELLOW)
    expect(chip(page, "Fünfzehn")).to_have_css("background-color", SURFACE)
    expect(row(page, "Januar 2026").locator(".chip").filter(has_text="30.11. Alt")).to_have_css(
        "background-color", RED
    )
    expect(row(page, "Januar 2026").locator(".count")).to_have_text("5")
    expect(page.locator("#tiles .tile")).to_have_count(4)
    expect(page.locator("#tiles .tile").first).to_contain_text("seit 41 Tagen überfällig")


def test_the_tiles_show_the_next_four_dates(site: Site, page: Page) -> None:
    for title, due in [
        ("Auto", "2026-09-01"),
        ("Bad", "2026-08-01"),
        ("Dach", "2026-07-01"),
        ("Eis", "2026-06-01"),
        ("Zahn", "2026-02-01"),
    ]:
        maintenance(site, title, due)
    page.goto(site.url)
    expect(page.locator("#tiles .tile")).to_contain_text(["Zahn", "Eis", "Dach", "Bad"])


def test_typed_markup_stays_text(site: Site, page: Page) -> None:
    maintenance(site, "<img src=x onerror=alert(1)>", "2026-02-01")
    page.goto(site.url)
    expect(chip(page, "<img src=x onerror=alert(1)>")).to_be_visible()
    expect(page.locator("#planner img")).to_have_count(0)


def test_wrong_input_is_explained_and_kept(site: Site, page: Page) -> None:
    page.goto(site.url)
    button(page, "Ersten Eintrag anlegen").click()
    page.get_by_label("Notiz", exact=True).fill("bleibt stehen")
    button(page, "Speichern").click()
    expect(page.locator("#form-error")).to_have_text("Bitte ein Datum eingeben.")
    page.get_by_label("Termin", exact=True).fill("2026-02-01")
    button(page, "Speichern").click()
    expect(page.locator("#form-error")).to_have_text("Bitte einen Namen eingeben.")
    expect(page.get_by_label("Name", exact=True)).to_have_attribute("aria-invalid", "true")
    expect(page.get_by_label("Notiz", exact=True)).to_have_value("bleibt stehen")


def test_a_double_click_on_save_adds_one_entry(site: Site, page: Page) -> None:
    page.goto(site.url)
    button(page, "Ersten Eintrag anlegen").click()
    page.get_by_label("Name", exact=True).fill("Einmal")
    page.get_by_label("Termin", exact=True).fill("2026-02-01")
    button(page, "Speichern").dblclick()
    expect(chip(page, "Einmal")).to_have_count(1)
    page.wait_for_timeout(300)
    assert len(json.loads(site.data.read_text("utf-8"))["entries"]) == 1


def test_a_tick_on_the_phone_appears_and_problems_show(site: Site, page: Page) -> None:
    maintenance(site, "Filter", "2026-01-12")
    site.household.run()
    page.goto(site.url)
    expect(chip(page, "Filter")).to_have_count(1)
    state = json.loads((site.folder / "reminders.json").read_text("utf-8"))
    for item in state["items"].values():
        if item["title"].startswith("Filter"):
            tick_on_phone(item, "2026-01-10")
    (site.folder / "reminders.json").write_text(json.dumps(state), "utf-8")
    site.household.run()
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.locator("#beyond .chip")).to_contain_text("10.01.2027")
    site.icloud.rename(site.folder / "gone")
    maintenance(site, "Neu", "2026-02-01")
    site.household.run()
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.locator("#problems")).to_contain_text("Kopie nach iCloud Drive")


def test_saving_a_stale_form_does_not_undo_a_tick(site: Site, page: Page) -> None:
    maintenance(site, "Filter", "2026-01-12")
    site.household.run()
    page.goto(site.url)
    chip(page, "Filter").click()
    page.get_by_label("Notiz", exact=True).fill("neu")
    ref = site.household.wall()["tiles"][0]["ref"]
    site.household.tick((ref["entry"], ref["key"]))
    button(page, "Speichern").click()
    expect(page.locator("#form-error")).to_contain_text("inzwischen geändert")
    expect(page.get_by_label("Termin", exact=True)).to_have_value("2027-01-10")


def boxes(page: Page, selector: str) -> list[FloatRect]:
    return [box for found in page.locator(selector).all() if (box := found.bounding_box())]


def overlap(a: FloatRect, b: FloatRect) -> bool:
    return (
        a["x"] < b["x"] + b["width"] - 0.5
        and b["x"] < a["x"] + a["width"] - 0.5
        and a["y"] < b["y"] + b["height"] - 0.5
        and b["y"] < a["y"] + a["height"] - 0.5
    )


@pytest.mark.parametrize("width", [1440, 700, 390])
def test_entries_neither_overlap_nor_leave_their_month(site: Site, page: Page, width: int) -> None:
    for number in range(8):
        maintenance(site, f"Eintrag {number} mit einem recht langen Namen", "2026-02-14")
    maintenance(site, "Ende " + "sehr lang " * 18, "2026-02-27")
    maintenance(site, "Monatsletzter", "2026-03-31")
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(site.url)
    expect(page.locator("#planner .chip")).to_have_count(10)
    chips = boxes(page, "#planner .chip")
    assert not [(a, b) for i, a in enumerate(chips) for b in chips[i + 1 :] if overlap(a, b)]
    for month in ("Februar 2026", "März 2026"):
        track = row(page, month).locator(".track").bounding_box()
        assert track and track["width"] >= 960
        for found in boxes(page, f"#planner .row:has-text('{month}') .chip"):
            assert found["x"] >= track["x"] - 1
            assert found["x"] + found["width"] <= track["x"] + track["width"] + 1
    last = chip(page, "Monatsletzter")
    mark, name = last.locator(".mark").bounding_box(), last.locator(".name").bounding_box()
    assert mark and name and name["x"] < mark["x"]
    tiles = boxes(page, "#tiles .tile")
    assert len({round(t["y"]) for t in tiles}) == (1 if width >= 900 else 2)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    expect(row(page, "Februar 2026").locator(".count")).to_have_class(re.compile("many"))


def test_short_names_are_whole_and_month_names_stay_on_one_line(site: Site, page: Page) -> None:
    for title, due in [
        ("Viel 0", "2026-07-16"),
        ("Rauchmelder prüfen", "2025-12-08"),
        ("Handyvertrag", "2026-09-07"),
        ("Heizung warten", "2026-12-31"),
    ]:
        maintenance(site, title, due)
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(site.url)
    expect(page.locator("#planner .chip")).to_have_count(4)
    cut = page.eval_on_selector_all(
        "#planner .chip .name",
        """names => names.filter(n => {
            // the text with its 12px of padding against the box, to the fraction of a pixel
            const range = document.createRange();
            range.selectNodeContents(n);
            const needed = range.getBoundingClientRect().width + 12;
            return needed > n.getBoundingClientRect().width + 0.05;
        }).map(n => n.textContent)""",
    )
    assert cut == []
    heights = {box["height"] for box in boxes(page, "#planner .month")}
    assert max(heights) <= 40


def test_the_legend_shows_the_colour_of_each_kind(site: Site, page: Page) -> None:
    maintenance(site, "Filter", "2026-02-01")
    page.goto(site.url)
    for kind, colour in [
        ("maintenance", "rgb(95, 158, 143)"),
        ("inspection", "rgb(138, 147, 201)"),
        ("cancellation", "rgb(168, 127, 159)"),
    ]:
        expect(page.locator(f"#legend .kind-{kind}")).to_have_css("border-left-color", colour)


def test_loading_the_page_raises_no_console_error(site: Site, page: Page) -> None:
    messages: list[str] = []
    page.on("console", lambda m: messages.append(m.text) if m.type == "error" else None)
    page.goto(site.url)
    expect(button(page, "Ersten Eintrag anlegen")).to_be_visible()
    assert messages == []


def test_unreadable_data_shows_no_empty_planner(site: Site, page: Page) -> None:
    site.data.parent.mkdir()
    site.data.write_text("{broken")
    page.goto(site.url)
    expect(page.locator("#problems")).to_contain_text("nicht lesbar")
    expect(page.locator("#planner")).to_be_hidden()
    expect(button(page, "Neuer Eintrag")).to_be_hidden()
    expect(button(page, "Ersten Eintrag anlegen")).to_be_hidden()
