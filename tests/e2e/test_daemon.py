"""The program as it is started: page, loop and stand-in in one process."""

import json
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from playwright.sync_api import Page, expect

ROOT = Path(__file__).parents[2]


def start(folder: Path) -> subprocess.Popen[str]:
    command = [sys.executable, "-m", "haushalt.daemon", "--stand-in", str(folder), "--port", "0"]
    return subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, text=True)


def wait_for(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < deadline, "nothing happened within 5 seconds"
        time.sleep(0.05)


def test_a_page_write_wakes_the_run_and_the_program_ends_on_request(
    tmp_path: Path, page: Page
) -> None:
    process = start(tmp_path)
    try:
        assert process.stdout
        url = process.stdout.readline().split()[-1:]
        assert url, "the program names no address"
        page.goto(url[0])
        page.get_by_role("button", name="Ersten Eintrag anlegen").click()
        page.get_by_label("Name", exact=True).fill("Filter wechseln")
        # Far enough in the future to stay ahead of the real clock, near enough to be reminded.
        page.get_by_label("Termin", exact=True).fill(time.strftime("%Y-%m-%d"))
        page.get_by_role("button", name="Speichern").click()
        expect(page.locator("#planner .chip")).to_contain_text("Filter wechseln")
        reminders = tmp_path / "reminders.json"
        copy = tmp_path / "icloud" / "haushalt" / "data.json"
        wait_for(lambda: "Filter wechseln: fällig" in reminders.read_text("utf-8"))
        wait_for(lambda: "Filter wechseln" in copy.read_text("utf-8"))
        assert "Filter" in (tmp_path / "data.json").read_text("utf-8")
        assert json.loads(reminders.read_text("utf-8"))["lists"]
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=5) == 0
    finally:
        process.kill()
        process.wait()
