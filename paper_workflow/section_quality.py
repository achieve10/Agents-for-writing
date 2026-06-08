from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass


_HEADING = re.compile(r"(?m)^#{1,3}\s+.+$")
_CITATION = re.compile(r"\\cite[a-zA-Z]*\{[^{}]+\}")
_CLAIM = re.compile(r"\[CLAIM\s+[^\]]+\]")
_DISPLAY_MATH = re.compile(r"\$\$.*?\$\$", re.DOTALL)
_INLINE_MATH = re.compile(r"(?<!\$)\$(?!\$).*?(?<!\$)\$(?!\$)", re.DOTALL)
_LATEX_COMMAND = re.compile(r"\\(?:ref|eqref|label)\{[^{}]+\}")
_NUMBER = re.compile(
    r"(?<![\w.])(?:\d+(?:\.\d+)?(?:[eE][+-]?\d+)?%?|O\([^)]+\))(?![\w.])"
)
_TECHNICAL_TERM = re.compile(
    r"\b[A-Z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)+\b|\b[A-Z]{2,}\b"
)
_REFERENCE = re.compile(r"(?:图|表|算法|定理|引理|公式|式)\s*[A-Za-z]?\d+(?:\.\d+)*")


@dataclass(frozen=True)
class ProtectedContentSnapshot:
    headings: tuple[str, ...]
    citations: tuple[str, ...]
    claim_markers: tuple[str, ...]
    formulas: tuple[str, ...]
    latex_commands: tuple[str, ...]
    numbers: tuple[str, ...]
    technical_terms: tuple[str, ...]
    references: tuple[str, ...]


@dataclass(frozen=True)
class ProtectedContentComparison:
    passed: bool
    issues: tuple[str, ...]


def snapshot_protected_content(text: str) -> ProtectedContentSnapshot:
    formulas = _DISPLAY_MATH.findall(text) + _INLINE_MATH.findall(text)
    return ProtectedContentSnapshot(
        headings=tuple(_HEADING.findall(text)),
        citations=tuple(_CITATION.findall(text)),
        claim_markers=tuple(_CLAIM.findall(text)),
        formulas=tuple(formulas),
        latex_commands=tuple(_LATEX_COMMAND.findall(text)),
        numbers=tuple(_NUMBER.findall(text)),
        technical_terms=tuple(_TECHNICAL_TERM.findall(text)),
        references=tuple(match.replace(" ", "") for match in _REFERENCE.findall(text)),
    )


def compare_protected_content(
    original: ProtectedContentSnapshot,
    revised_text: str,
) -> ProtectedContentComparison:
    revised = snapshot_protected_content(revised_text)
    issues: list[str] = []
    for label, before, after in (
        ("Markdown headings", original.headings, revised.headings),
        ("citation commands", original.citations, revised.citations),
        ("claim markers", original.claim_markers, revised.claim_markers),
        ("mathematical formulas", original.formulas, revised.formulas),
        ("LaTeX references", original.latex_commands, revised.latex_commands),
        ("numeric values", original.numbers, revised.numbers),
        ("technical terms", original.technical_terms, revised.technical_terms),
        ("figure/theorem/algorithm references", original.references, revised.references),
    ):
        if Counter(before) != Counter(after):
            issues.append(f"Protected {label} changed.")
    return ProtectedContentComparison(passed=not issues, issues=tuple(issues))
