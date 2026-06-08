from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from paper_workflow.evidence import (
    CitationChecker,
    create_user_resolution_template,
    validate_user_resolution,
)
from paper_workflow.literature import ArxivProvider, CrossrefProvider, ReferenceRecord
from paper_workflow.overlap import OverlapChecker


class LiteratureTests(unittest.TestCase):
    def test_crossref_and_arxiv_records_are_traceable_bibtex(self) -> None:
        crossref = CrossrefProvider(
            fetch_json=lambda _url: {
                "message": {
                    "items": [
                        {
                            "title": ["Verified Research Method"],
                            "author": [{"given": "Ada", "family": "Chen"}],
                            "published-online": {"date-parts": [[2025]]},
                            "URL": "https://doi.org/10.1/example",
                            "DOI": "10.1/example",
                        }
                    ]
                }
            }
        )
        arxiv = ArxivProvider(
            fetch_text=lambda _url: """
            <feed xmlns="http://www.w3.org/2005/Atom"><entry>
            <id>http://arxiv.org/abs/2601.01234</id>
            <title>Verified Algorithm Study</title>
            <published>2026-01-01T00:00:00Z</published>
            <author><name>Bo Li</name></author>
            </entry></feed>"""
        )
        records = crossref.search("research method") + arxiv.search("verified algorithm")
        self.assertEqual(len(records), 2)
        self.assertTrue(all(record.verified for record in records))
        self.assertIn("doi =", records[0].bibtex())
        self.assertIn("eprint =", records[1].bibtex())


class EvidenceGateTests(unittest.TestCase):
    def test_citation_and_claim_source_matrix_reject_unsupported_claims(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            matrix = Path(directory) / "claim_source_matrix.md"
            checker = CitationChecker()
            records = [
                ReferenceRecord(
                    key="chen2025secure",
                    title="Verified Research Method",
                    authors=("Ada Chen",),
                    year="2025",
                    url="https://doi.org/10.1/example",
                    identifier="10.1/example",
                    provider="crossref",
                )
            ]
            result = checker.check(
                "Prior art is discussed \\cite{missing}. Accuracy improves by 12.3%.",
                records,
                [
                    {
                        "id": "C1",
                        "text": "Accuracy improves by 12.3%.",
                        "type": "experimental_result",
                        "source": "",
                    }
                ],
                matrix,
            )
            self.assertFalse(result.passed)
            self.assertIn("missing", result.report)
            self.assertIn("unsupported", matrix.read_text(encoding="utf-8"))

    def test_proposed_evaluation_language_does_not_claim_result(self) -> None:
        result = CitationChecker().check(
            "## Proposed Evaluation\nWe will measure expected metrics.",
            [],
            [{"id": "C1", "text": "Evaluation is proposed.", "type": "plan", "source": "source:method"}],
            Path(tempfile.gettempdir()) / "claim_source_matrix_fixture.md",
        )
        self.assertTrue(result.passed)

    def test_human_resolution_requires_completed_decision(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "user_resolution_template.md"
            create_user_resolution_template(path, "citation conflict", ["C1"])
            self.assertFalse(validate_user_resolution(path))
            path.write_text(
                path.read_text(encoding="utf-8").replace(
                    "Decision: [REQUIRED]", "Decision: accept supported revision"
                ),
                encoding="utf-8",
            )
            self.assertTrue(validate_user_resolution(path))


class OverlapTests(unittest.TestCase):
    def test_large_reused_passage_is_high_risk(self) -> None:
        passage = (
            "This research method combines a primary processing layer with "
            "a secondary verification mechanism under the stated assumptions "
            "and the documented experimental conditions."
        )
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "overlap_report.md"
            result = OverlapChecker(min_words=14).check(
                f"Introduction\n{passage}",
                {"paper1.tex": f"Abstract\n{passage}"},
                report,
            )
            self.assertFalse(result.passed)
            self.assertIn("high", report.read_text(encoding="utf-8").lower())

    def test_included_text_dependency_is_checked_for_overlap(self) -> None:
        reused = " ".join(["included methodology language"] * 15)
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "overlap.md"
            result = OverlapChecker(min_words=10).check(reused, {"section.tex": reused}, report)
            self.assertFalse(result.passed)


if __name__ == "__main__":
    unittest.main()
