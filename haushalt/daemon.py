"""The program as it runs: the page on one thread, the reminding loop on the other.

Only the file-backed stand-in for Apple Reminders is connected, so a folder of its own holds
everything: the data, the reminders and the copy.

    python3 -m haushalt.daemon --stand-in FOLDER [--port 8765]
"""

import argparse
import logging
import signal
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from types import FrameType

from haushalt.bridge import FakeBridge
from haushalt.household import Household
from haushalt.ownlist import OwnList
from haushalt.store import Backup, Store
from haushalt.web import make_server

PORT = 8765
EVERY = 5 * 60  # seconds


class SystemClock:
    def now(self) -> datetime:
        return datetime.now()


def stand_in(folder: Path) -> Household:
    icloud = folder / "icloud"
    icloud.mkdir(parents=True, exist_ok=True)
    return Household(
        Store(folder / "data.json"),
        OwnList(FakeBridge(folder / "reminders.json")),
        Backup(icloud),
        SystemClock(),
    )


def main() -> None:
    parser = argparse.ArgumentParser(prog="haushalt.daemon", description="Was ansteht")
    parser.add_argument("--stand-in", required=True, type=Path, metavar="FOLDER")
    parser.add_argument("--port", type=int, default=PORT)
    arguments = parser.parse_args()
    logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s")

    wake, stop = threading.Event(), threading.Event()

    def end(signum: int, frame: FrameType | None) -> None:
        stop.set()
        wake.set()

    signal.signal(signal.SIGTERM, end)
    signal.signal(signal.SIGINT, end)
    try:
        household = stand_in(arguments.stand_in)
        server = make_server(household, arguments.port, wake.set)
    except (OSError, OverflowError) as error:
        sys.exit(f"haushalt: cannot start: {error}")
    serving = threading.Thread(target=server.serve_forever, daemon=True)
    serving.start()
    print(f"haushalt: http://{server.host}/", flush=True)
    while not stop.is_set():
        wake.clear()
        household.run()
        # Wall-clock time in short slices, so a run follows soon after the Mac wakes from sleep.
        due = time.time() + EVERY
        while not wake.is_set() and time.time() < due:
            wake.wait(5)
    server.shutdown()
    server.server_close()


if __name__ == "__main__":
    main()
