from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .io import read_text, write_json, write_text


class CheckpointStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def save(self, state: dict[str, Any]) -> None:
        write_json(self.path, state)

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            raise FileNotFoundError(f"Checkpoint does not exist: {self.path}")
        return json.loads(read_text(self.path))


def append_decision(log_path: Path, node: str, detail: str) -> None:
    existing = read_text(log_path) if log_path.exists() else "# Decision Log\n\n"
    timestamp = datetime.now(timezone.utc).isoformat()
    write_text(log_path, existing + f"- {timestamp} | `{node}` | {detail}\n")
