from dataclasses import dataclass
from datetime import date, datetime
from secrets import token_hex
from typing import Any, Protocol

from haushalt import plan
from haushalt.ownlist import OwnList
from haushalt.store import Backup, Store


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

    def run(self) -> None:
        pass

    def wall(self) -> Wall:
        shown = plan.wall(self._store.load()["entries"], self._today())
        return shown | {"problems": []}

    def entry(self, entry_id: str) -> dict[str, Any]:
        return self._store.load()["entries"][entry_id]

    def add(self, draft: Draft) -> Wall:
        data = self._store.load()
        data["entries"][f"e_{token_hex(8)}"] = self._new_entry(draft)
        self._store.save(data)
        return self.wall()

    def change(self, entry_id: str, draft: Draft) -> Wall:
        return self.wall()

    def tick(self, ref: Ref) -> Wall:
        data = self._store.load()
        entry_id, key = ref
        entry = data["entries"].get(entry_id)
        today = self._today()
        if entry and plan.tick(entry, key, today, today):
            self._store.save(data)
        return self.wall()

    def cancel(self, entry_id: str) -> Wall:
        data = self._store.load()
        data["entries"][entry_id]["ended"] = True
        self._store.save(data)
        return self.wall()

    def delete(self, entry_id: str) -> Wall:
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
