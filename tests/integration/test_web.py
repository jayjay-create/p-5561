"""The HTTP interface and its guards."""

import json
import threading
from collections.abc import Iterator
from http.client import HTTPConnection
from pathlib import Path
from typing import Any

import pytest

from haushalt.web import make_server
from support import DRAFTS, Home


class Client:
    def __init__(self, port: int, woken: list[None]) -> None:
        self.port = port
        self.woken = woken
        self.host = f"127.0.0.1:{port}"

    def send(
        self, method: str, path: str, body: Any = None, drop: str = "", **changed: str
    ) -> tuple[int, Any, dict[str, str]]:
        headers = {"Host": self.host}
        if method != "GET":
            headers |= {
                "Content-Type": "application/json",
                "X-Haushalt": "1",
                "Origin": f"http://{self.host}",
            }
        headers |= {name.replace("_", "-"): value for name, value in changed.items()}
        headers.pop(drop, None)
        raw = body if isinstance(body, bytes | None) else json.dumps(body).encode()
        connection = HTTPConnection("127.0.0.1", self.port, timeout=5)
        connection.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        for name, value in headers.items():
            connection.putheader(name, value)
        if method != "GET" and "Content-Length" not in headers:
            connection.putheader("Content-Length", str(len(raw or b"")))
        connection.endheaders(raw)
        answer = connection.getresponse()
        content = answer.read()
        connection.close()
        kind = answer.headers.get("Content-Type", "")
        return (
            answer.status,
            json.loads(content) if kind.startswith("application/json") else content,
            dict(answer.headers),
        )


@pytest.fixture
def served(tmp_path: Path) -> Iterator[tuple[Home, Client]]:
    home = Home(tmp_path)
    woken: list[None] = []
    server = make_server(home.household, 0, lambda: woken.append(None))
    client = Client(server.server_port, woken)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    yield home, client
    server.shutdown()
    server.server_close()
    thread.join()


def titles(wall: dict[str, Any]) -> list[str]:
    rows = [i for month in wall["months"] for i in month["items"]]
    return [i["title"] for i in rows + wall["beyond"]]


def test_every_request_of_the_interface(served: tuple[Home, Client]) -> None:
    _, client = served
    status, wall, _headers = client.send("GET", "/api/wall")
    assert (status, wall["empty"]) == (200, True)
    status, preview, _headers = client.send("POST", "/api/preview", DRAFTS["cancellation"])
    assert (status, preview["due"]) == (200, "2026-09-30")
    assert len(client.woken) == 0
    status, wall, _headers = client.send("POST", "/api/entries", DRAFTS["cancellation"])
    assert (status, titles(wall), len(client.woken)) == (200, ["Stromvertrag"], 1)
    ref = wall["tiles"][0]["ref"]
    status, entry, _headers = client.send("GET", f"/api/entries/{ref['entry']}")
    assert (status, entry) == (200, DRAFTS["cancellation"] | {"id": ref["entry"]})
    changed = DRAFTS["cancellation"] | {"title": "Gas"}
    status, wall, _headers = client.send("PUT", f"/api/entries/{ref['entry']}", changed)
    assert (status, titles(wall)) == (200, ["Gas"])
    status, wall, _headers = client.send("POST", "/api/tick", ref)
    assert (status, wall["tiles"][0]["due"]) == (200, "2027-09-30")
    status, wall, _headers = client.send("POST", f"/api/entries/{ref['entry']}/cancel")
    assert (status, titles(wall)) == (200, [])
    status, wall, _headers = client.send("POST", "/api/entries", DRAFTS["maintenance"])
    other = wall["tiles"][0]["ref"]["entry"]
    status, entry, _headers = client.send("GET", f"/api/entries/{other}")
    assert entry == DRAFTS["maintenance"] | {"id": other}
    status, wall, _headers = client.send("DELETE", f"/api/entries/{other}")
    assert (status, titles(wall), len(client.woken)) == (200, [], 6)


@pytest.mark.parametrize(
    "drop, changed",
    [
        ("Content-Type", {}),
        ("", {"Content_Type": "text/plain"}),
        ("X-Haushalt", {}),
        ("Origin", {}),
        ("", {"Origin": "http://evil.example"}),
        ("Host", {}),
        ("", {"Host": "evil.example"}),
    ],
)
def test_a_write_without_its_guards_is_refused(
    served: tuple[Home, Client], drop: str, changed: dict[str, str]
) -> None:
    home, client = served
    status, _, _headers = client.send(
        "POST", "/api/entries", DRAFTS["maintenance"], drop=drop, **changed
    )
    assert status == 403
    assert home.household.wall()["empty"] is True and not client.woken


def test_reading_needs_the_expected_host(served: tuple[Home, Client]) -> None:
    _, client = served
    for path in ("/api/wall", "/"):
        assert client.send("GET", path, Host="evil.example")[0] == 403
    assert client.send("GET", "/", Host=client.host)[0] == 200


@pytest.mark.parametrize(
    "field, value",
    [
        ("title", ""),
        ("title", "   "),
        ("title", "x" * 201),
        ("title", None),
        ("title", "\ud800"),
        ("note", "x" * 2001),
        ("first_due", "31.01.2026"),
        ("first_due", "2026-02-30"),
        ("first_due", "0001-01-01"),
        ("first_due", "9999-12-31"),
        ("every", [0, "months"]),
        ("every", [-1, "months"]),
        ("every", [1.5, "months"]),
        ("every", [True, "months"]),
        ("every", [1, "fortnights"]),
        ("every", [1001, "years"]),
        ("every", [1, []]),
        ("mode", "sometimes"),
        ("lead_days", -1),
        ("lead_days", 731),
        ("lead_days", "7"),
        ("kind", "birthday"),
        ("kind", []),
    ],
)
def test_wrong_input_saves_nothing_and_says_why(
    served: tuple[Home, Client], field: str, value: Any
) -> None:
    home, client = served
    status, answer, _headers = client.send(
        "POST", "/api/entries", DRAFTS["maintenance"] | {field: value}
    )
    assert (status, answer["field"]) == (422, field)
    assert answer["message"]
    assert not home.data.exists()


def test_wrong_cancellation_input(served: tuple[Home, Client]) -> None:
    home, client = served
    base = DRAFTS["cancellation"]
    for field, draft in [
        ("contract_end", base | {"contract_end": ""}),
        ("notice", base | {"notice": [-1, "months"]}),
        ("renewal", base | {"renewal": [0, "months"]}),
        # A single term whose deadline has passed would never show.
        ("contract_end", base | {"contract_end": "2026-02-01", "renewal": None}),
    ]:
        for path in ("/api/entries", "/api/preview"):
            status, answer, _headers = client.send("POST", path, draft)
            assert (status, answer["field"]) == (422, field), draft
    assert not home.data.exists()


def test_preview_needs_no_title(served: tuple[Home, Client]) -> None:
    _, client = served
    status, answer, _headers = client.send(
        "POST", "/api/preview", DRAFTS["cancellation"] | {"title": ""}
    )
    assert (status, answer["due"]) == (200, "2026-09-30")


@pytest.mark.parametrize(
    "method, path, body, status",
    [
        ("POST", "/api/entries", b"{oops", 400),
        ("POST", "/api/entries", b"[1]", 400),
        ("POST", "/api/entries", b"[" * 60000, 400),
        ("POST", "/api/tick", b"{}", 400),
        ("POST", "/api/tick", b'{"entry": [], "key": 1}', 400),
        ("POST", "/api/entries", b"x" * 70000, 413),
        ("GET", "/api/entries/e_none", None, 404),
        ("DELETE", "/api/entries/e_none", None, 404),
        ("PUT", "/api/entries/e_none", b"{}", 404),
        ("POST", "/api/entries/e_none/cancel", None, 404),
        ("GET", "/../haushalt/web.py", None, 404),
        ("GET", "/nothing", None, 404),
    ],
)
def test_bad_requests(
    served: tuple[Home, Client], method: str, path: str, body: bytes | None, status: int
) -> None:
    home, client = served
    assert client.send(method, path, body)[0] == status
    assert not home.data.exists()


def test_only_a_cancellation_can_be_cancelled_and_no_kind_changes(
    served: tuple[Home, Client],
) -> None:
    _, client = served
    wall = client.send("POST", "/api/entries", DRAFTS["maintenance"])[1]
    entry = wall["tiles"][0]["ref"]["entry"]
    assert client.send("POST", f"/api/entries/{entry}/cancel")[0] == 422
    status, answer, _headers = client.send("PUT", f"/api/entries/{entry}", DRAFTS["cancellation"])
    assert (status, answer["field"]) == (422, "kind")


def test_unreadable_data_refuses_writes(served: tuple[Home, Client]) -> None:
    home, client = served
    home.data.parent.mkdir()
    home.data.write_text("{broken")
    status, wall, _headers = client.send("GET", "/api/wall")
    assert (status, wall["problems"][0]["code"], wall["empty"]) == (200, "data_unreadable", False)
    status, answer, _headers = client.send("POST", "/api/entries", DRAFTS["maintenance"])
    assert status == 503 and "nicht lesbar" in answer["message"]
    assert home.data.read_text() == "{broken"


def test_a_failed_save_is_answered_with_a_message(
    served: tuple[Home, Client], monkeypatch: pytest.MonkeyPatch
) -> None:
    home, client = served

    def fail(*_: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("os.replace", fail)
    status, answer, _headers = client.send("POST", "/api/entries", DRAFTS["maintenance"])
    assert status == 500 and "gespeichert" in answer["message"]
    assert not home.data.exists()


def test_page_files_are_served_with_guarding_headers(served: tuple[Home, Client]) -> None:
    _, client = served
    for path, kind in [
        ("/", "text/html"),
        ("/app.js", "text/javascript"),
        ("/style.css", "text/css"),
    ]:
        status, _, headers = client.send("GET", path)
        assert status == 200 and headers["Content-Type"].startswith(kind)
        assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
        assert headers["X-Content-Type-Options"] == "nosniff"
