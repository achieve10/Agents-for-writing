from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .config import WorkflowConfig


def ensure_under(path: Path, root: Path) -> Path:
    resolved = path.resolve()
    resolved_root = root.resolve()
    try:
        resolved.relative_to(resolved_root)
    except ValueError as exc:
        raise ValueError(f"Path {resolved} is outside {resolved_root}") from exc
    return resolved


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def write_json(path: Path, value: Any) -> None:
    write_text(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class SourceValidator:
    def __init__(self, config: "WorkflowConfig") -> None:
        self.config = config

    def validate_sources(self) -> list[Path]:
        required: list[Path] = []
        for path in self.config.manuscripts + self.config.simulation_files:
            if not path.is_file():
                raise FileNotFoundError(f"Required source file does not exist: {path}")
            required.append(path)
        for directory in self.config.simulation_directories:
            if not directory.is_dir():
                raise FileNotFoundError(f"Required source directory does not exist: {directory}")
            files = sorted(path for path in directory.rglob("*") if path.is_file())
            if not files:
                raise ValueError(f"Required source directory contains no files: {directory}")
            required.extend(files)
        for directory in self.config.reference_roots:
            if not directory.is_dir():
                raise FileNotFoundError(f"Required reference directory does not exist: {directory}")
            files = sorted(path for path in directory.rglob("*.pdf") if path.is_file())
            if not files:
                raise ValueError(f"Required reference directory contains no PDF files: {directory}")
            required.extend(files)
        return required

    def build_manifest(self) -> list[dict[str, str]]:
        entries = []
        read_at = datetime.now(timezone.utc).isoformat()
        for path in self.validate_sources():
            kind = "source"
            if path.suffix.lower() == ".pdf" and any(
                path.resolve().is_relative_to(root.resolve()) for root in self.config.reference_roots
            ):
                kind = "reference_pdf"
            entries.append(
                {
                    "path": str(path.resolve()),
                    "kind": kind,
                    "suffix": path.suffix.lower(),
                    "sha256": file_hash(path),
                    "read_at": read_at,
                }
            )
        return entries

    def write_manifest(self) -> Path:
        target = self.config.memory_dir / "source_manifest.json"
        write_json(target, self.build_manifest())
        return target
