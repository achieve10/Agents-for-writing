from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .io import file_hash, read_text


_INPUT = re.compile(r"\\(?:input|include)\s*\{([^}]+)\}")
_BIB = re.compile(r"\\(?:bibliography|addbibresource)\s*\{([^}]+)\}")
_GRAPHIC = re.compile(r"\\includegraphics(?:\[[^\]]*\])?\s*\{([^}]+)\}")
_GRAPHICSPATH = re.compile(r"\\graphicspath\s*\{((?:\{[^}]*\})+)\}")
_INNER_PATH = re.compile(r"\{([^}]*)\}")
_MACRO = re.compile(
    r"\\(?:newcommand|renewcommand)\s*\{(\\[A-Za-z@]+)\}|"
    r"\\DeclareMathOperator\s*\{(\\[A-Za-z@]+)\}|"
    r"\\def\s*(\\[A-Za-z@]+)"
)
_NEW_THEOREM = re.compile(r"\\newtheorem\s*\{([^}]+)\}")
_ENV = re.compile(r"\\begin\s*\{([^}]+)\}")


class LatexDependencyResolver:
    def __init__(
        self, allow_missing_figures: bool = True, allowed_roots: tuple[Path, ...] = ()
    ) -> None:
        self.allow_missing_figures = allow_missing_figures
        self.allowed_roots = tuple(root.resolve() for root in allowed_roots)

    def resolve(self, entry_points: tuple[Path, ...]) -> dict[str, Any]:
        dependencies: list[dict[str, Any]] = []
        seen: set[Path] = set()
        macros: set[str] = set()
        theorem_environments: set[str] = set()
        counts: dict[str, int] = {"table": 0, "algorithm": 0, "algorithmic": 0}
        warnings: list[str] = []
        permitted = self.allowed_roots or tuple(entry.resolve().parent for entry in entry_points)

        def require_permitted(path: Path) -> Path:
            resolved = path.resolve()
            for root in permitted:
                try:
                    resolved.relative_to(root)
                    return resolved
                except ValueError:
                    continue
            raise ValueError(f"Dependency is outside permitted LaTeX roots: {resolved}")

        def add(path: Path, kind: str, command: str, origin: Path | None) -> bool:
            resolved = require_permitted(path)
            exists = resolved.exists() and resolved.is_file()
            record = {
                "path": str(resolved),
                "type": kind,
                "command": command,
                "origin": str(origin.resolve()) if origin else "",
                "exists": exists,
                "sha256": file_hash(resolved) if exists else "",
            }
            if resolved not in seen:
                dependencies.append(record)
                seen.add(resolved)
            return exists

        def suffix_path(base: Path, raw: str, suffix: str) -> Path:
            path = base / raw.strip()
            return path if path.suffix else path.with_suffix(suffix)

        def visit_tex(path: Path, kind: str = "tex", command: str = "entry", origin: Path | None = None) -> None:
            resolved = path.resolve()
            if resolved in seen:
                return
            if not add(resolved, kind, command, origin):
                raise FileNotFoundError(f"Required LaTeX source dependency does not exist: {resolved}")
            text = read_text(resolved)
            for match in _MACRO.finditer(text):
                macros.add(next(value for value in match.groups() if value))
            theorem_environments.update(_NEW_THEOREM.findall(text))
            environments = _ENV.findall(text)
            theorem_environments.update(
                name for name in environments if name in {"theorem", "lemma", "proposition", "proof", "corollary"}
            )
            for counted in counts:
                counts[counted] += environments.count(counted)
            paths = [""] 
            for group in _GRAPHICSPATH.findall(text):
                paths.extend(_INNER_PATH.findall(group))
            for raw in _INPUT.findall(text):
                visit_tex(suffix_path(resolved.parent, raw, ".tex"), "tex", "input/include", resolved)
            for raw_group in _BIB.findall(text):
                for raw in raw_group.split(","):
                    bib = suffix_path(resolved.parent, raw, ".bib")
                    if not add(bib, "bibliography", "bibliography", resolved):
                        raise FileNotFoundError(f"Required bibliography dependency does not exist: {bib.resolve()}")
            for raw in _GRAPHIC.findall(text):
                found: Path | None = None
                choices = ("", ".pdf", ".png", ".jpg", ".jpeg", ".eps")
                for graphic_dir in paths:
                    candidate_base = resolved.parent / graphic_dir / raw.strip()
                    for extension in choices:
                        candidate = candidate_base if candidate_base.suffix else candidate_base.with_suffix(extension)
                        if candidate.is_file():
                            found = candidate
                            break
                    if found:
                        break
                if found:
                    add(found, "figure", "includegraphics", resolved)
                else:
                    missing = (resolved.parent / paths[-1] / raw.strip()).resolve()
                    message = f"Figure dependency not resolved: {missing}"
                    warnings.append(message)
                    if not self.allow_missing_figures:
                        raise FileNotFoundError(message)

        for entry in entry_points:
            visit_tex(entry, "manuscript")
        return {
            "dependencies": dependencies,
            "macros": sorted(macros),
            "theorem_environments": sorted(theorem_environments),
            "environment_counts": counts,
            "warnings": warnings,
        }
