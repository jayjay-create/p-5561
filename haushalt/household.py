import logging
from collections.abc import Iterator
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from datetime import date, datetime
from secrets import token_hex
from threading import Lock
from typing import Any, Protocol

from haushalt import plan
from haushalt.ownlist import BridgeError, OwnList
from haushalt.store import Backup, Data, Store


class Clock(Protocol):
    def now(self) -> datetime: ...


@dataclass(frozen=True)
class Maintenance:
    title: str
    note: str
    first_due: date
    every: tuple[int, str]
    mode: str = "after_completion"
    lead_days: int = 7


@dataclass(frozen=True)
class Inspection:
    title: str
    note: str
    first_due: date
    every: tuple[int, str]
    mode: str = "after_completion"
    lead_days: int = 28


@dataclass(frozen=True)
class Cancellation:
    title: str
    note: str
    contract_end: date
    notice: tuple[int, str]
    renewal: tuple[int, str] | None
    lead_days: int = 42


Draft = Maintenance | Inspection | Cancellation
Ref = tuple[str, str]
Wall = dict[str, Any]
log = logging.getLogger(__name__)

KINDS: dict[type, str] = {
    Maintenance: "maintenance",
    Inspection: "inspection",
    Cancellation: plan.CANCELLATION,
}


class Household:
    def __init__(self, store: Store, reminders: OwnList, backup: Backup, clock: Clock) -> None:
        self._store = store
        self._reminders = reminders
        self._backup = backup
        self._clock = clock
        self._lock = Lock()
        self._problems: dict[str, str] = {}

    def run(self) -> None:
        """Read ticks and bring the reminders up to date. Never raises."""
        try:
            self._remind()
        except BridgeError as error:
            self._problems = {"reminders": error.code}
        except Exception:
            log.exception("run failed")
        else:
            self._problems.pop("run", None)

    def _remind(self) -> None:
        with self._lock:
            known = self._store.load()["list"]["id"]
        list_id = self._reminders.ensure_list(known)
        with self._editing() as data:
            data["list"]["id"] = list_id
            rids = list(data["reminders"])
        seen = self._reminders.fetch(list_id, rids)
        # The ledger is saved before the list is touched, so a crash leaves no duplicates.
        with self._editing() as data:
            ops = plan.reconcile(data, seen, self._clock.now())
            planned = deepcopy(data["reminders"])
        done, failure = self._reminders.apply(list_id, ops)
        with self._editing() as data:
            records = data["reminders"]
            for op in ops:
                # Only records nobody touched meanwhile take the result.
                if op.rid not in done or records.get(op.rid) != planned[op.rid]:
                    continue
                if op.kind == "delete":
                    del records[op.rid]
                elif op.kind == "complete":
                    plan.release(records[op.rid], "settled")
                else:
                    records[op.rid]["missing_since"] = None
        if failure:
            raise BridgeError(failure)

    @contextmanager
    def _editing(self) -> Iterator[Data]:
        """The data under the lock, saved where it was changed."""
        with self._lock:
            data = self._store.load()
            before = deepcopy(data)
            yield data
            if data != before:
                self._store.save(data)

    def wall(self) -> Wall:
        shown = plan.wall(self._store.load()["entries"], self._today())
        return shown | {"problems": []}

    def entry(self, entry_id: str) -> dict[str, Any]:
        return self._store.load()["entries"][entry_id]

    def add(self, draft: Draft) -> Wall:
        with self._editing() as data:
            data["entries"][f"e_{token_hex(8)}"] = self._new_entry(draft)
        return self.wall()

    def change(self, entry_id: str, draft: Draft) -> Wall:
        today = self._today()
        with self._editing() as data:
            old = data["entries"][entry_id]
            entry = self._new_entry(draft)
            if isinstance(draft, Cancellation):
                self._keep_terms(old, entry, today)
            else:
                self._keep_rhythm(old, entry)
            data["entries"][entry_id] = entry
            still_open = {key for key, _ in plan.occurrences(entry, today)}
            for record in data["reminders"].values():
                if record["entry"] == entry_id and record["state"] == "open":
                    if record["key"] not in still_open:
                        plan.release(record, "remove")
        return self.wall()

    @staticmethod
    def _keep_rhythm(old: plan.Entry, entry: plan.Entry) -> None:
        entry["last_done"] = old["last_done"]
        if [entry[k] for k in ("due", "every", "mode")] == [old[k] for k in ("due", "every", "mode")]:
            entry["anchor"] = old["anchor"]

    @staticmethod
    def _keep_terms(old: plan.Entry, entry: plan.Entry, today: date) -> None:
        dates = ("contract_end", "notice", "renewal")
        if [entry[k] for k in dates] == [old[k] for k in dates]:
            entry["first_open"], entry["decided"] = old["first_open"], old["decided"]
            return
        # With new dates, start at the oldest term still missed, so none gets lost.
        first = plan.first_term(entry, today)
        missed = [date.fromisoformat(k) for k, due in plan.occurrences(old, today) if due < today]
        if missed:
            first = min(first, next(plan.term_ends(entry, min(missed)), first))
        entry["first_open"] = first.isoformat()

    def tick(self, ref: Ref) -> Wall:
        entry_id, key = ref
        today = self._today()
        with self._editing() as data:
            entry = data["entries"].get(entry_id)
            if entry and plan.tick(entry, key, today, today):
                plan.release_entry(data, entry_id, "complete", key)
        return self.wall()

    def cancel(self, entry_id: str) -> Wall:
        with self._editing() as data:
            data["entries"][entry_id]["ended"] = True
            plan.release_entry(data, entry_id, "complete")
        return self.wall()

    def delete(self, entry_id: str) -> Wall:
        with self._editing() as data:
            del data["entries"][entry_id]
            plan.release_entry(data, entry_id, "remove")
        return self.wall()

    def preview(self, draft: Draft) -> dict[str, Any]:
        entry = self._new_entry(draft)
        if isinstance(draft, Cancellation):
            end = date.fromisoformat(entry["first_open"])
            due = plan.deadline(entry, end)
            text = f"Kündigen bis {due:%d.%m.%Y} (Vertragsende {end:%d.%m.%Y})"
        else:
            due = draft.first_due
            text = f"Nächster Termin am {due:%d.%m.%Y}"
        return {"due": due.isoformat(), "text": text}

    def _today(self) -> date:
        return self._clock.now().date()

    def _new_entry(self, draft: Draft) -> plan.Entry:
        entry: plan.Entry = {
            "kind": KINDS[type(draft)],
            "title": draft.title,
            "note": draft.note,
            "lead_days": draft.lead_days,
        }
        if isinstance(draft, Cancellation):
            entry |= {
                "contract_end": draft.contract_end.isoformat(),
                "notice": list(draft.notice),
                "renewal": list(draft.renewal) if draft.renewal else None,
                "decided": [],
                "ended": False,
            }
            entry["first_open"] = plan.first_term(entry, self._today()).isoformat()
        else:
            entry |= {
                "every": list(draft.every),
                "mode": draft.mode,
                "anchor": draft.first_due.isoformat(),
                "due": draft.first_due.isoformat(),
                "last_done": None,
            }
        return entry
