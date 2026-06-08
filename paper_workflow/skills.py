from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from .io import read_text, write_text


class SkillReadError(RuntimeError):
    pass


_ALIASES = {
    "word": ("docx", "word", "documents"),
    "pdf": ("pdf",),
    "latex": ("latex", "tex-authoring", "latex-writing"),
    "writing": ("academic-writing", "paper-writing", "manuscript-writing", "research-writing"),
    "literature": ("literature-search", "literature-review", "research-search"),
    "citation": ("citation", "citation-checker", "reference-verification"),
}


class SkillLoader:
    def __init__(
        self,
        roots: tuple[Path, ...],
        log_path: Path,
        mandatory_categories: frozenset[str] = frozenset({"word", "pdf"}),
    ) -> None:
        self.roots = tuple(root.resolve() for root in roots)
        self.log_path = log_path
        self.mandatory_categories = mandatory_categories

    def _skill_paths(self) -> list[Path]:
        paths: list[Path] = []
        for root in self.roots:
            if root.exists():
                paths.extend(root.rglob("SKILL.md"))
        return sorted(set(paths))

    @staticmethod
    def _matches(path: Path, category: str) -> bool:
        target = path.parent.name.lower()
        return any(alias in target for alias in _ALIASES.get(category, (category.lower(),)))

    def load_for_agent(self, agent: str, categories: tuple[str, ...]) -> list[dict[str, str]]:
        available = self._skill_paths()
        records: list[dict[str, str]] = []
        timestamp = datetime.now(timezone.utc).isoformat()
        for category in categories:
            matches = [path for path in available if self._matches(path, category)]
            if not matches:
                self._append_log(
                    f"- {timestamp} | `{agent}` | `{category}` | no installed matching skill found\n"
                )
                if category in self.mandatory_categories:
                    raise SkillReadError(
                        f"Required installed skill category not found for {agent}: {category}"
                    )
                continue
            for path in matches:
                try:
                    content = read_text(path)
                except (OSError, UnicodeError) as exc:
                    raise SkillReadError(
                        f"Installed skill could not be read for {agent}: {path.resolve()}"
                    ) from exc
                record = {
                    "agent": agent,
                    "category": category,
                    "path": str(path.resolve()),
                    "read_at": timestamp,
                    "guidance": content,
                }
                records.append(record)
                self._append_log(
                    f"- {timestamp} | `{agent}` | `{category}` | `{path.resolve()}`\n"
                )
        return records

    def _append_log(self, line: str) -> None:
        existing = read_text(self.log_path) if self.log_path.exists() else "# Skill Usage Log\n\n"
        write_text(self.log_path, existing + line)
