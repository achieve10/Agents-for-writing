from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from paper_workflow.evidence import CitationChecker
from paper_workflow.exporters import export_docx, export_latex
from paper_workflow.graph import (
    create_graph,
    route_after_citations,
    route_after_integration,
    route_after_integrity,
    route_after_logic_transfer,
    route_after_overlap,
    route_after_thesis_review,
    route_after_thesis_revision,
)


class ExporterTests(unittest.TestCase):
    def test_latex_export_writes_document_and_bibliography(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            export_latex("# Title\n\n## Abstract\n\nSupported text.", "@article{x}", root / "thesis.tex", root / "refs.bib")
            self.assertIn("\\title{Title}", (root / "thesis.tex").read_text(encoding="utf-8"))
            self.assertEqual((root / "refs.bib").read_text(encoding="utf-8"), "@article{x}\n")

    def test_latex_export_normalizes_numbered_heading_depth_and_deduplicates_chapters(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            markdown = (
                "# 第一章 绪论\n\n"
                "## 1.3 国内外研究现状\n\n"
                "## 1.3.1 理论贡献\n\n"
                "# 第一章 绪论\n\n"
                "## 1.4 本文的主要工作\n"
            )
            export_latex(markdown, "", root / "thesis.tex", root / "refs.bib")
            latex = (root / "thesis.tex").read_text(encoding="utf-8")

            self.assertEqual(latex.count("\\chapter{绪论}"), 1)
            self.assertIn("\\section{国内外研究现状}", latex)
            self.assertIn("\\subsection{理论贡献}", latex)
            self.assertNotIn("\\section{.1 理论贡献}", latex)

    def test_latex_export_numbers_only_cited_references_in_first_use_order(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            markdown = (
                "# Title\n\n"
                "## Method\n\n"
                "Second source first \\cite{beta}, then both \\cite{alpha,beta}."
            )
            bibtex = """
@article{alpha,
  title = {Alpha Study},
  author = {Alice One and Bob Two and Carol Three},
  year = {2024},
  doi = {10.1000/alpha}
}
@article{beta,
  title = {Beta Study},
  author = {David Four and Erin Five},
  year = {2023},
  official_citation = {David Four and Erin Five. Beta Study. Official Journal, 2023.}
}
@article{unused,
  title = {Unused Study},
  author = {Nobody},
  year = {2020}
}
""".strip()

            export_latex(markdown, bibtex, root / "thesis.tex", root / "refs.bib")
            latex = (root / "thesis.tex").read_text(encoding="utf-8")

            self.assertIn("Second source first [1], then both [2, 1].", latex)
            self.assertIn("[1] David Four and Erin Five. Beta Study. Official Journal, 2023.", latex)
            self.assertIn("[2] Alice One; Bob Two; Carol Three. Alpha Study. 2024.", latex)
            self.assertNotIn("Unused Study", latex)
            self.assertNotIn("\\bibliography{references}", latex)
            self.assertLess(latex.index("[2] Alice One"), latex.index("\\end{document}"))

    def test_existing_reference_section_does_not_affect_numbering(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            markdown = (
                "# Title\n\n"
                "## Method\n\n"
                "Used source \\cite{used}.\n\n"
                "## 参考文献\n\n"
                "Old generated entry \\cite{unused}.\n\n"
                "## Appendix\n\n"
                "Appendix text."
            )
            bibtex = """
@article{used, title={Used}, author={Author One}, year={2025}}
@article{unused, title={Unused}, author={Author Two}, year={2024}}
""".strip()

            export_latex(markdown, bibtex, root / "thesis.tex", root / "refs.bib")
            latex = (root / "thesis.tex").read_text(encoding="utf-8")

            self.assertIn("Used source [1].", latex)
            self.assertNotIn("Old generated entry", latex)
            self.assertNotIn("Unused", latex)
            self.assertIn("Appendix text.", latex)

    def test_docx_falls_back_to_python_docx_when_pandoc_unavailable(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "thesis.docx"
            route = export_docx("# Title\n\n## Method\n\nText.", output, pandoc_finder=lambda _: None)
            self.assertEqual(route, "python-docx")
            with ZipFile(output) as archive:
                self.assertIn("word/document.xml", archive.namelist())

    def test_docx_export_appends_numbered_references(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "thesis.docx"
            bibtex = """
@article{paper,
  title = {A Complete Paper Title},
  author = {First Author and Second Author},
  year = {2025},
  url = {https://example.com/paper}
}
""".strip()

            export_docx(
                "# Title\n\n## Method\n\nSupported claim \\cite{paper}.",
                output,
                pandoc_finder=lambda _: None,
                bibtex=bibtex,
            )

            with ZipFile(output) as archive:
                xml = archive.read("word/document.xml").decode("utf-8")
            self.assertIn("Supported claim [1].", xml)
            self.assertIn("参考文献", xml)
            self.assertIn("[1] First Author; Second Author. A Complete Paper Title. 2025.", xml)

    def test_docx_prefers_pandoc_when_available(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "thesis.docx"

            def runner(_command: list[str]) -> None:
                output.write_bytes(b"pandoc-output")

            route = export_docx(
                "# Title", output, pandoc_finder=lambda _: "C:/tools/pandoc.exe", runner=runner
            )
            self.assertEqual(route, "pandoc")
            self.assertEqual(output.read_bytes(), b"pandoc-output")


class GraphRoutingTests(unittest.TestCase):
    def test_routes_thesis_integration_reviews_citations_and_overlap_gates(self) -> None:
        self.assertEqual(route_after_integration({"thesis_integration_passed": False}), "human_stop")
        self.assertEqual(route_after_integration({"thesis_integration_passed": True}), "outline_agent")
        self.assertEqual(route_after_thesis_review({"review_passed": True}), "integrity_audit")
        self.assertEqual(
            route_after_thesis_review({"review_passed": False, "revision_round": 3, "unresolved_conflicts": []}),
            "human_stop",
        )
        self.assertEqual(route_after_citations({"citation_passed": False}), "human_stop")
        self.assertEqual(route_after_citations({"citation_passed": True}), "overlap_checker")
        self.assertEqual(route_after_integrity({"integrity_passed": False}), "human_stop")
        self.assertEqual(route_after_integrity({"integrity_passed": True}), "citation_checker")
        self.assertEqual(route_after_overlap({"overlap_passed": False}), "human_stop")
        self.assertEqual(route_after_overlap({"overlap_passed": True}), "logic_transfer_checker")
        self.assertEqual(route_after_logic_transfer({"logic_transfer_passed": False}), "human_stop")
        self.assertEqual(route_after_logic_transfer({"logic_transfer_passed": True}), "final_editor")
        self.assertEqual(route_after_thesis_revision({"unresolved_conflicts": ["bad response"]}), "human_stop")

    def test_graph_can_be_constructed_without_novelty_gate(self) -> None:
        graph = create_graph(None)
        self.assertIsNotNone(graph)
        graph_text = repr(graph)
        self.assertNotIn("novelty_gate", graph_text)


class ExperimentGateTests(unittest.TestCase):
    def test_no_new_experiment_language_is_allowed(self) -> None:
        result = CitationChecker().check(
            "## Experiment\n\nThis thesis summarizes existing experiments and proposes evaluation design.",
            [],
            [{"id": "C1", "text": "existing experiment design is summarized", "type": "experiment_design", "source": "source:paper1"}],
            Path(tempfile.gettempdir()) / "claim_source_matrix_allowed.md",
            {"paper1"},
        )
        self.assertTrue(result.passed)

    def test_unsupported_numeric_experimental_result_fails(self) -> None:
        result = CitationChecker().check(
            "## Experiment\n\nThe proposed method improves accuracy by 17.3% over baselines.",
            [],
            [],
            Path(tempfile.gettempdir()) / "claim_source_matrix_blocked.md",
            set(),
        )
        self.assertFalse(result.passed)
        self.assertIn("Unsupported numerical experimental claim", result.report)


if __name__ == "__main__":
    unittest.main()
