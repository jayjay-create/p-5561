"""The page and its JSON interface, on 127.0.0.1 only."""

import json
import logging
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from haushalt.household import Household, Invalid, NotFound, draft_from_json
from haushalt.store import DataProblem

STATIC = Path(__file__).parent / "static"
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}
BODY_LIMIT = 64 * 1024
DRAIN_LIMIT = 1024 * 1024
POLICY = (
    "default-src 'self'; img-src data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)
log = logging.getLogger(__name__)


class Refused(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


class Handler(BaseHTTPRequestHandler):
    server: Server
    timeout = 10

    def do_GET(self) -> None:
        self._answer(self._read)

    def do_POST(self) -> None:
        self._answer(self._write)

    do_PUT = do_DELETE = do_POST

    def log_message(self, format: str, *args: Any) -> None:
        log.debug(format, *args)

    def _answer(self, handle: Callable[[], None]) -> None:
        try:
            if self.headers.get_all("Host") != [self.server.host]:
                self._drain()
                raise Refused(403, "Unbekannter Host.")
            handle()
        except Refused as refused:
            self._send_json(refused.status, {"message": refused.message})
        except Invalid as invalid:
            self._send_json(422, {"field": invalid.field, "message": invalid.message})
        except NotFound:
            self._send_json(404, {"message": "Diesen Eintrag gibt es nicht mehr."})
        except DataProblem as problem:
            self._send_json(503, {"message": problem.message})
        except Exception:
            log.exception("request failed")
            self._send_json(500, {"message": "Das hat nicht geklappt, nichts wurde gespeichert."})

    def _read(self) -> None:
        if self.path in FILES:
            name, kind = FILES[self.path]
            self._send(200, kind, (STATIC / name).read_bytes())
        elif self.path == "/api/wall":
            self._send_json(200, self.server.household.wall())
        elif len(parts := self.path.split("/")) == 4 and parts[1:3] == ["api", "entries"]:
            self._send_json(200, self.server.household.entry(parts[3]))
        else:
            raise Refused(404, "Nicht gefunden.")

    def _write(self) -> None:
        body = self._body()
        content_type = self.headers.get("Content-Type", "").split(";")[0].strip()
        if (
            content_type != "application/json"
            or self.headers.get("X-Haushalt") != "1"
            or self.headers.get("Origin") != f"http://{self.server.host}"
        ):
            raise Refused(403, "Diese Anfrage kommt nicht von der Seite.")
        household = self.server.household
        match self.command, self.path.split("/")[1:]:
            case "POST", ["api", "preview"]:
                self._send_json(200, household.preview(draft_from_json(_object(body))))
                return
            case "POST", ["api", "tick"]:
                ref = _object(body)
                entry, key = ref.get("entry"), ref.get("key")
                if not isinstance(entry, str) or not isinstance(key, str):
                    raise Refused(400, "Die Anfrage ist unvollständig.")
                wall = household.tick((entry, key))
            case "POST", ["api", "entries"]:
                wall = household.add(draft_from_json(_object(body)))
            case "PUT", ["api", "entries", entry_id]:
                household.entry(entry_id)
                wall = household.change(entry_id, draft_from_json(_object(body)))
            case "POST", ["api", "entries", entry_id, "cancel"]:
                wall = household.cancel(entry_id)
            case "DELETE", ["api", "entries", entry_id]:
                wall = household.delete(entry_id)
            case _:
                raise Refused(404, "Nicht gefunden.")
        self.server.wake()
        self._send_json(200, wall)

    def _body(self) -> bytes:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        if length < 0 or "Transfer-Encoding" in self.headers:
            raise Refused(400, "Die Länge der Anfrage fehlt.")
        if length > BODY_LIMIT:
            self._drain()
            raise Refused(413, "Die Eingabe ist zu groß.")
        return self.rfile.read(length)

    def _drain(self) -> None:
        """Take in what was sent, so that the refusal arrives instead of a reset."""
        length = self.headers.get("Content-Length", "0")
        if length.isdecimal():
            self.rfile.read(min(int(length), DRAIN_LIMIT))

    def _send_json(self, status: int, value: Any) -> None:
        content = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self._send(status, "application/json; charset=utf-8", content)

    def _send(self, status: int, kind: str, content: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Content-Security-Policy", POLICY)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)


def _object(body: bytes) -> dict[str, Any]:
    try:
        value = json.loads(body.decode("utf-8"))
    except ValueError, RecursionError:
        value = None
    if not isinstance(value, dict):
        raise Refused(400, "Die Anfrage ist nicht lesbar.")
    return value


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, household: Household, port: int, wake: Callable[[], None]) -> None:
        super().__init__(("127.0.0.1", port), Handler)
        self.household = household
        self.wake = wake
        self.host = f"127.0.0.1:{self.server_port}"


def make_server(household: Household, port: int, wake: Callable[[], None]) -> Server:
    return Server(household, port, wake)
