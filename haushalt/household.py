import logging
from collections.abc import Iterator
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import date, datetime
from secrets import token_hex
from threading import Lock
from typing import Any, Protocol

from haushalt import plan
from haushalt.dates import shift
from haushalt.ownlist import BridgeError, OwnList
from haushalt.store import UNITS, Backup, Data, DataProblem, Store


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

PROBLEMS = {
    "reminders_denied": "Kein Zugriff auf Erinnerungen. Es wird gerade nicht erinnert.",
    "reminders_failed": "Erinnerungen sind nicht erreichbar. Es wird gerade nicht erinnert.",
    "copy_failed": "Die Kopie nach iCloud Drive ist fehlgeschlagen.",
    "run_failed": "Der letzte Lauf ist fehlgeschlagen.",
}


class Invalid(Exception):
    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field
        self.message = message


class NotFound(Exception):
    pass


LONGEST = {"days": 36500, "weeks": 5200, "months": 1200, "years": 100}  # 100 years each
TITLE_LIMIT, NOTE_LIMIT, LEAD_LIMIT = 200, 2000, 730
YEARS = range(2000, 2101)
PASSED = "Die Kündigungsfrist dieses Vertrags ist schon vorbei."


def _text(value: Any, field: str, limit: int) -> str:
    if not isinstance(value, str):
        raise Invalid(field, "Bitte einen Text eingeben.")
    if any("\ud800" <= char <= "\udfff" for char in value):
        raise Invalid(field, "Der Text enthält ungültige Zeichen.")
    if len(value) > limit:
        raise Invalid(field, f"Höchstens {limit} Zeichen.")
    return value


def _date(value: Any, field: str) -> date:
    try:
        if not isinstance(value, str) or len(value) != 10:
            raise ValueError
        found = date.fromisoformat(value)
    except ValueError:
        raise Invalid(field, "Bitte ein Datum eingeben.") from None
    return found


def _span(value: Any) -> tuple[int, str]:
    if isinstance(value, list | tuple) and len(value) == 2:
        return value[0], value[1]
    return 0, ""


def _check_span(span: tuple[int, str], field: str, least: int) -> None:
    count, unit = span
    if unit not in UNITS:
        raise Invalid(field, "Bitte eine Einheit wählen.")
    if type(count) is not int or not least <= count <= LONGEST[unit]:
        raise Invalid(field, f"Bitte eine ganze Zahl von {least} bis {LONGEST[unit]} eingeben.")


def _check(draft: Draft) -> Draft:
    """The draft with its texts tidied; raises `Invalid`. The title may still be empty."""
    title = " ".join(_text(draft.title, "title", TITLE_LIMIT).split())
    note = _text(draft.note, "note", NOTE_LIMIT).strip()
    if type(draft.lead_days) is not int or not 0 <= draft.lead_days <= LEAD_LIMIT:
        raise Invalid("lead_days", f"Bitte eine Zahl von 0 bis {LEAD_LIMIT} Tagen eingeben.")
    if isinstance(draft, Cancellation):
        if draft.contract_end.year not in YEARS:
            raise Invalid("contract_end", "Bitte ein Datum zwischen 2000 und 2100 eingeben.")
        _check_span(draft.notice, "notice", 0)
        if draft.renewal is not None:
            _check_span(draft.renewal, "renewal", 1)
    else:
        if draft.first_due.year not in YEARS:
            raise Invalid("first_due", "Bitte ein Datum zwischen 2000 und 2100 eingeben.")
        _check_span(draft.every, "every", 1)
        if draft.mode not in ("after_completion", "fixed"):
            raise Invalid("mode", "Bitte wählen, wie sich der Termin wiederholt.")
    return replace(draft, title=title, note=note)


def _complete(draft: Draft) -> Draft:
    draft = _check(draft)
    if not draft.title:
        raise Invalid("title", "Bitte einen Namen eingeben.")
    return draft


def draft_from_json(body: dict[str, Any]) -> Draft:
    kind = body.get("kind")
    common = {"title": body.get("title"), "note": body.get("note", "")}
    if "lead_days" in body:
        common["lead_days"] = body["lead_days"]
    if kind == plan.CANCELLATION:
        renewal = body.get("renewal")
        return Cancellation(
            contract_end=_date(body.get("contract_end"), "contract_end"),
            notice=_span(body.get("notice")),
            renewal=None if renewal is None else _span(renewal),
            **common,
        )
    if kind in ("maintenance", "inspection"):
        cls = Maintenance if kind == "maintenance" else Inspection
        return cls(
            first_due=_date(body.get("first_due"), "first_due"),
            every=_span(body.get("every")),
            mode=body.get("mode", "after_completion"),
            **common,
        )
    raise Invalid("kind", "Bitte eine Art wählen.")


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
        self._last_run: datetime | None = None

    def run(self) -> None:
        """Read ticks, bring the reminders up to date and copy the data. Never raises."""
        problems: dict[str, str] = {}
        try:
            with self._lock:
                self._load()
            try:
                problems |= self._remind()
            except BridgeError as error:
                code = "reminders_denied" if error.code == "denied" else "reminders_failed"
                problems[code] = PROBLEMS[code]
            except DataProblem:
                raise
            except Exception:
                log.exception("reminding failed")
                problems["run_failed"] = PROBLEMS["run_failed"]
            try:
                self._copy()
            except OSError:
                log.exception("copy failed")
                problems["copy_failed"] = PROBLEMS["copy_failed"]
        except DataProblem as problem:
            log.warning("%s", problem)  # wall() finds and reports it itself
        except Exception:
            log.exception("run failed")
            problems["run_failed"] = PROBLEMS["run_failed"]
        self._problems = problems
        self._last_run = self._clock.now()

    def _load(self) -> Data:
        if not self._store.exists() and self._backup.holds_entries():
            raise DataProblem(
                "data_missing",
                f"Die Datendatei fehlt, in iCloud Drive liegt eine Kopie: {self._backup.path}. "
                f"Zum Wiederherstellen die Kopie nach {self._store.path} legen.",
            )
        return self._store.load()

    def _copy(self) -> None:
        with self._lock:
            self._load()
            content = self._store.content() if self._store.exists() else None
        if content is not None:
            self._backup.copy(content)

    def _remind(self) -> dict[str, str]:
        with self._lock:
            known = self._load()["list"]["id"]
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
        twice = sorted(found.title for found in seen.values() if found.duplicate)
        if failure and failure != "duplicate":
            raise BridgeError(failure)
        if not twice:
            return {}
        names = ", ".join(f"„{title}“" for title in twice)
        return {"duplicate": f"Doppelt vorhandene Erinnerung: {names}. Keine wird geändert."}

    @contextmanager
    def _editing(self) -> Iterator[Data]:
        """The data under the lock, saved where it was changed."""
        with self._lock:
            data = self._load()
            before = deepcopy(data)
            yield data
            if data != before:
                self._store.save(data)

    def wall(self) -> Wall:
        problems = [{"code": code, "text": text} for code, text in self._problems.items()]
        try:
            with self._lock:
                entries = self._load()["entries"]
        except DataProblem as problem:
            entries = {}
            problems = [{"code": problem.code, "text": problem.message}]
        last_run = self._last_run.isoformat(timespec="seconds") if self._last_run else None
        shown = plan.wall(entries, self._today())
        if any(p["code"].startswith("data_") for p in problems):
            shown["empty"] = False  # nothing is shown, which does not mean nothing is there
        return shown | {"problems": problems, "last_run": last_run}

    def entry(self, entry_id: str) -> dict[str, Any]:
        """The fields of an entry, shaped like the draft that would save it again."""
        with self._lock:
            entry = self._existing(self._load(), entry_id)
        fields = {k: entry[k] for k in ("kind", "title", "note", "lead_days")} | {"id": entry_id}
        if entry["kind"] == plan.CANCELLATION:
            return fields | {k: entry[k] for k in ("contract_end", "notice", "renewal")}
        return fields | {"first_due": entry["due"], "every": entry["every"], "mode": entry["mode"]}

    @staticmethod
    def _existing(data: Data, entry_id: str) -> plan.Entry:
        entry: plan.Entry | None = data["entries"].get(entry_id)
        if entry is None or entry.get("ended"):
            raise NotFound(entry_id)
        return entry

    def add(self, draft: Draft) -> Wall:
        draft = _complete(draft)
        self._refuse_passed(draft)
        with self._editing() as data:
            data["entries"][f"e_{token_hex(8)}"] = self._new_entry(draft)
        return self.wall()

    def change(self, entry_id: str, draft: Draft) -> Wall:
        today = self._today()
        draft = _complete(draft)
        with self._editing() as data:
            old = self._existing(data, entry_id)
            if KINDS[type(draft)] != old["kind"]:
                raise Invalid("kind", "Die Art eines Eintrags lässt sich nicht ändern.")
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
        # A fixed rhythm counts from no completion, so none is kept for it.
        entry["last_done"] = old["last_done"] if entry["mode"] == "after_completion" else None
        if [entry[k] for k in ("due", "every", "mode")] == [
            old[k] for k in ("due", "every", "mode")
        ]:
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
        if entry["renewal"] is None and not missed and plan.deadline(entry, first) < today:
            raise Invalid("contract_end", PASSED)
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
            entry = self._existing(data, entry_id)
            if entry["kind"] != plan.CANCELLATION:
                raise Invalid(
                    "kind", "Nur eine Kündigungsfrist lässt sich als gekündigt markieren."
                )
            entry["ended"] = True
            plan.release_entry(data, entry_id, "complete")
        return self.wall()

    def delete(self, entry_id: str) -> Wall:
        with self._editing() as data:
            self._existing(data, entry_id)
            del data["entries"][entry_id]
            plan.release_entry(data, entry_id, "remove")
        return self.wall()

    def _refuse_passed(self, draft: Draft) -> None:
        """A single term whose deadline has passed would never show."""
        if isinstance(draft, Cancellation) and draft.renewal is None:
            every, unit = draft.notice
            if shift(draft.contract_end, -every, unit) < self._today():
                raise Invalid("contract_end", PASSED)

    def preview(self, draft: Draft) -> dict[str, Any]:
        draft = _check(draft)
        self._refuse_passed(draft)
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
