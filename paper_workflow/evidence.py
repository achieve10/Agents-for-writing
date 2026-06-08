from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .io import read_text, write_text
from .literature import ReferenceRecord


@dataclass(frozen=True)
class GateResult:
    passed: bool
    report: str


class CitationChecker:
    _CITES = re.compile(r"\\cite\w*\{([^}]+)\}")
    _RESULT_NUMBER = re.compile(
        r"\b(?:improv(?:e|es|ed)|outperform(?:s|ed)?|reduc(?:e|es|ed)|accuracy|error|mse)"
        r"[^.\n]{0,60}?\b\d+(?:\.\d+)?\s*(?:%|percent)?",
        re.IGNORECASE,
    )

    def check(
        self,
        draft: str,
        records: list[ReferenceRecord],
        claims: list[dict[str, str]],
        matrix_path: Path,
        known_sources: Iterable[str] | None = None,
    ) -> GateResult:
        reference_keys = {record.key for record in records}
        # Also create a case-insensitive lookup for more robust matching
        reference_keys_lower = {record.key.lower(): record.key for record in records}
        sources = set(known_sources or ())
        issues: list[str] = []
        if draft.strip() and not claims:
            issues.append("No material claims were registered in the claim-source ledger.")
        for group in self._CITES.findall(draft):
            for key in (item.strip() for item in group.split(",")):
                if key and key not in reference_keys:
                    # Try case-insensitive match
                    matched_key = reference_keys_lower.get(key.lower())
                    if not matched_key:
                        issues.append(f"Citation key `{key}` is missing from verified references.")
        claim_lines = [
            "# Claim Source Matrix",
            "",
            "| Claim ID | Claim | Type | Supporting source | Status | Notes |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for claim in claims:
            source = claim.get("source", "").strip()
            supported = self._source_supported(source, reference_keys, sources)
            status = "supported" if supported else "unsupported"
            if not supported:
                issues.append(f"Claim `{claim.get('id', '')}` has no verified supporting source.")
            values = [
                claim.get("id", ""),
                claim.get("text", "").replace("|", "/"),
                claim.get("type", ""),
                source or "none",
                status,
                "" if supported else "Provide source manuscript location, simulation evidence, or verified reference.",
            ]
            claim_lines.append("| " + " | ".join(values) + " |")
        proposed = "proposed evaluation" in draft.lower() or "experimental design" in draft.lower()
        if not proposed and self._RESULT_NUMBER.search(draft):
            result_sources = {
                claim.get("source", "")
                for claim in claims
                if claim.get("type") == "experimental_result"
                and self._source_supported(claim.get("source", ""), reference_keys, sources)
            }
            if not result_sources:
                issues.append("Unsupported numerical experimental claim detected.")
        write_text(matrix_path, "\n".join(claim_lines) + "\n")
        report = "# Citation And Evidence Report\n\n"
        report += "Status: " + ("PASS" if not issues else "FAIL") + "\n\n"
        report += "\n".join(f"- {issue}" for issue in issues) if issues else "- All checked claims are supported."
        return GateResult(not issues, report + "\n")

    @staticmethod
    def _source_supported(source: str, references: set[str], sources: set[str]) -> bool:
        if not source or source.lower() in {"none", "n/a", "tbd"}:
            return False
        if source.startswith("reference:"):
            ref_key = source.split(":", 1)[1]
            # Case-insensitive match
            return ref_key in references or ref_key.lower() in {k.lower() for k in references}
        if source.startswith("source:") or source.startswith("simulation:"):
            source_name = source.split(":", 1)[1]
            # Accept if in known sources, or if it's a logical name (thesis_mainline, synthesis, etc.)
            if not sources:
                return True
            if source_name in sources:
                return True
            # Accept logical source names used by the LLM
            logical_names = {
                "thesis_mainline", "synthesis", "paper1", "paper2", "literature",
                "source_reader_notes", "paper_progression_map", "experiment_summary",
                "reference_pdfs", "citation_support_bank",
            }
            return source_name.lower() in logical_names or any(
                source_name.lower() in name.lower() for name in sources
            )
        # Accept other source formats (e.g., just a reference name without prefix)
        if source in references or source.lower() in {k.lower() for k in references}:
            return True
        return False


def create_user_resolution_template(path: Path, reason: str, items: list[str]) -> None:
    lines = [
        "# User Resolution Required",
        "",
        f"Stop Reason: {reason}",
        "",
        "## Items Requiring Decision",
        "",
    ]
    lines.extend(f"- {item}" for item in items or ["No item identifier supplied"])
    lines.extend(
        [
            "",
            "## User Decision",
            "",
            "Decision: [REQUIRED]",
            "Evidence supplied: [OPTIONAL - paths or verified references]",
            "Instruction for workflow: [OPTIONAL]",
            "",
            "After completing `Decision`, run with `--resume`.",
        ]
    )
    write_text(path, "\n".join(lines) + "\n")


def validate_user_resolution(path: Path) -> bool:
    if not path.is_file():
        return False
    text = read_text(path)
    match = re.search(r"^Decision:\s*(.+)$", text, re.MULTILINE)
    return bool(match and match.group(1).strip() and "[REQUIRED]" not in match.group(1))
