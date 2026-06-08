from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from paper_workflow.latex_dependencies import LatexDependencyResolver
from paper_workflow.skills import SkillLoader, SkillReadError


class SkillLoaderTests(unittest.TestCase):
    def test_agent_reads_relevant_installed_skill_and_writes_log(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            skill = root / "docx" / "SKILL.md"
            skill.parent.mkdir()
            skill.write_text("# DOCX\nWord document export guidance.", encoding="utf-8")
            log = root / "workspace" / "memory" / "skill_usage_log.md"
            loader = SkillLoader((root,), log)
            records = loader.load_for_agent("exporter", ("word",))
            self.assertEqual(records[0]["path"], str(skill.resolve()))
            self.assertIn("exporter", log.read_text(encoding="utf-8"))

    def test_unreadable_relevant_skill_stops_workflow(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            unreadable = root / "docx" / "SKILL.md"
            unreadable.mkdir(parents=True)
            loader = SkillLoader((root,), root / "skill_usage_log.md")
            with self.assertRaises(SkillReadError):
                loader.load_for_agent("exporter", ("word",))

    def test_unrelated_skill_names_are_not_loaded_for_latex_or_writing(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            unrelated = root / "requesting-code-review" / "SKILL.md"
            unrelated.parent.mkdir()
            unrelated.write_text("# Code review", encoding="utf-8")
            loader = SkillLoader((root,), root / "skill_usage_log.md", mandatory_categories=frozenset())
            self.assertEqual(loader.load_for_agent("writer", ("latex", "writing")), [])


class DependencyResolverTests(unittest.TestCase):
    def test_resolves_tex_bib_figure_and_structural_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "sections").mkdir()
            (root / "figures").mkdir()
            main = root / "main.tex"
            main.write_text(
                "\\graphicspath{{figures/}}\n"
                "\\newcommand{\\BRO}{Method-A}\n"
                "\\newtheorem{lemma}{Lemma}\n"
                "\\input{sections/method}\n"
                "\\bibliography{refs}\n"
                "\\includegraphics{plot}\n",
                encoding="utf-8",
            )
            method = root / "sections" / "method.tex"
            method.write_text(
                "\\begin{table}tabular\\end{table}\n"
                "\\begin{algorithm}steps\\end{algorithm}\n"
                "\\begin{lemma}claim\\end{lemma}\n",
                encoding="utf-8",
            )
            bib = root / "refs.bib"
            bib.write_text("@article{x, title={Verified}}", encoding="utf-8")
            figure = root / "figures" / "plot.pdf"
            figure.write_bytes(b"%PDF fixture")
            report = LatexDependencyResolver(allow_missing_figures=False).resolve((main,))
            paths = {Path(item["path"]).name for item in report["dependencies"]}
            self.assertEqual(paths, {"main.tex", "method.tex", "refs.bib", "plot.pdf"})
            self.assertIn("\\BRO", report["macros"])
            self.assertIn("lemma", report["theorem_environments"])
            self.assertEqual(report["environment_counts"]["table"], 1)
            self.assertEqual(report["environment_counts"]["algorithm"], 1)

    def test_missing_included_source_is_blocking(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            main = Path(directory) / "main.tex"
            main.write_text("\\input{missing}", encoding="utf-8")
            with self.assertRaises(FileNotFoundError):
                LatexDependencyResolver().resolve((main,))

    def test_dependency_outside_allowed_roots_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "project"
            project.mkdir()
            outside = root / "secret.tex"
            outside.write_text("outside", encoding="utf-8")
            main = project / "main.tex"
            main.write_text("\\input{../secret}", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "outside permitted LaTeX roots"):
                LatexDependencyResolver(allowed_roots=(project,)).resolve((main,))


if __name__ == "__main__":
    unittest.main()
