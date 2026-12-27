from pathlib import Path
from typing import Any


class FakeBridge:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path

    def call(self, request: dict[str, Any]) -> dict[str, Any]:
        return {"ok": False, "error": "not_built"}
