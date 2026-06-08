from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

from .io import write_text


@dataclass(frozen=True)
class OverlapResult:
    passed: bool
    matches: list[dict[str, str]]


class OverlapChecker:
    def __init__(self, min_words: int = 35, ratio: float = 0.86) -> None:
        self.min_words = min_words
        self.ratio = ratio

    @staticmethod
    def _passages(text: str) -> list[str]:
        clean = re.sub(r"\\[A-Za-z]+\{[^}]*\}", " ", text)
        return [
            " ".join(part.split())
            for part in re.split(r"\n\s*\n|(?<=[.!?])\s+", clean)
            if len(part.split()) >= 5
        ]

    def check(self, draft: str, sources: dict[str, str], report_path: Path) -> OverlapResult:
        matches: list[dict[str, str]] = []
        draft_passages = [text for text in self._passages(draft) if len(text.split()) >= self.min_words]
        for draft_text in draft_passages:
            for name, source in sources.items():
                for source_text in self._passages(source):
                    if len(source_text.split()) < self.min_words:
                        continue
                    similarity = SequenceMatcher(None, draft_text.lower(), source_text.lower()).ratio()
                    if similarity >= self.ratio:
                        matches.append(
                            {
                                "source": name,
                                "similarity": f"{similarity:.2f}",
                                "passage": draft_text,
                                "risk": "high",
                            }
                        )
                        break
        lines = ["# Overlap Report", "", f"Status: {'FAIL' if matches else 'PASS'}", ""]
        if matches:
            for match in matches:
                lines.extend(
                    [
                        f"## High Risk Match - {match['source']}",
                        "",
                        f"- Similarity: {match['similarity']}",
                        f"- Risk: {match['risk']}",
                        f"- Passage: {match['passage']}",
                        "- Action: Rewrite or obtain human resolution before export.",
                        "",
                    ]
                )
        else:
            lines.append("- No high-risk reused passage detected.")
        write_text(report_path, "\n".join(lines) + "\n")
        return OverlapResult(not matches, matches)
