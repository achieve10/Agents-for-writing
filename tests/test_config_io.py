from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from paper_workflow.checkpoint import CheckpointStore
from paper_workflow.config import WorkflowConfig
from paper_workflow.io import SourceValidator, ensure_under, read_text, write_text


class ConfigIOTests(unittest.TestCase):
    def test_config_loads_private_literature_queries_and_forbidden_terms(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            input_root = root / "input"
            workspace = root / "workspace"
            input_root.mkdir()
            workspace.mkdir()
            paper1 = input_root / "paper1.tex"
            paper2 = input_root / "paper2.tex"
            paper1.write_text("paper one", encoding="utf-8")
            paper2.write_text("paper two", encoding="utf-8")
            mapping = {
                "input_root": str(input_root),
                "workspace_root": str(workspace),
                "project": {"mode": "thesis_synthesis"},
                "input": {"manuscripts": [str(paper1), str(paper2)]},
                "workspace": {
                    "memory": str(workspace / "memory"),
                    "drafts": str(workspace / "drafts"),
                    "outputs": str(workspace / "outputs"),
                    "reports": str(workspace / "reports"),
                    "checkpoint": str(workspace / "memory" / "checkpoint.json"),
                },
                "literature": {
                    "providers": ["crossref"],
                    "queries": ["private topic query"],
                    "topics": ["private topic category"],
                },
                "workflow": {"forbidden_terms": ["PrivateMethod"]},
            }

            config = WorkflowConfig.from_mapping(mapping)

            self.assertEqual(config.literature_queries, ("private topic query",))
            self.assertEqual(config.literature_topics, ("private topic category",))
            self.assertEqual(config.forbidden_terms, ("PrivateMethod",))

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.inputs = self.root / "input data"
        self.inputs.mkdir()
        self.workspace = self.inputs / "_agent_workflow"
        self.workspace.mkdir()
        self.paper1 = self.inputs / "paper one.tex"
        self.paper2 = self.inputs / "paper two.tex"
        self.paper1.write_text("\\section{Method}\ncontent one", encoding="utf-8")
        self.paper2.write_text("\\section{Method}\ncontent two", encoding="utf-8")
        self.sim_dir = self.inputs / "paper one simulation"
        self.sim_dir.mkdir()
        (self.sim_dir / "experiment.m").write_text("% result generation", encoding="utf-8")
        self.sim_file = self.inputs / "paper two simulation.m"
        self.sim_file.write_text("% algorithm", encoding="utf-8")
        self.reference_dir = self.inputs / "cankaowenxian"
        self.reference_dir.mkdir()
        self.reference_pdf = self.reference_dir / "10.pdf"
        self.reference_pdf.write_bytes(b"%PDF-1.4\nreference")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _mapping(self) -> dict:
        return {
            "input_root": str(self.inputs),
            "workspace_root": str(self.workspace),
            "project": {"mode": "thesis_synthesis"},
            "input": {
                "manuscripts": [str(self.paper1), str(self.paper2)],
                "simulation_directories": [str(self.sim_dir)],
                "simulation_files": [str(self.sim_file)],
                "reference_roots": [str(self.reference_dir)],
            },
            "workspace": {
                "memory": str(self.workspace / "memory"),
                "drafts": str(self.workspace / "drafts"),
                "outputs": str(self.workspace / "outputs"),
                "reports": str(self.workspace / "reports"),
                "checkpoint": str(self.workspace / "memory" / "checkpoint.json"),
            },
            "outputs": {"tex": "thesis_draft.tex", "docx": "thesis_draft.docx"},
            "prompts": {"required": ["reader.md"]},
            "workflow": {
                "max_revision_rounds": 3,
                "require_new_research_contribution": False,
                "require_new_experiment": False,
                "forbid_fabricated_results": True,
                "forbid_fabricated_citations": True,
                "forbid_large_text_reuse": True,
            },
            "skills": {"roots": [], "agent_categories": {}},
            "literature": {"providers": ["crossref", "arxiv"]},
        }

    def test_config_separates_read_only_inputs_and_writable_workspace(self) -> None:
        config = WorkflowConfig.from_mapping(self._mapping())
        config.validate()
        self.assertEqual(config.input_root, self.inputs.resolve())
        self.assertEqual(config.workspace_root, self.workspace.resolve())
        self.assertEqual(config.project_mode, "thesis_synthesis")
        self.assertIn(self.reference_dir.resolve(), config.reference_roots)
        self.assertEqual(config.reports_dir, (self.workspace / "reports").resolve())
        self.assertEqual(config.tex_output_name, "thesis_draft.tex")
        self.assertEqual(config.docx_output_name, "thesis_draft.docx")
        self.assertFalse(config.require_new_research_contribution)
        self.assertFalse(config.require_new_experiment)
        for path in config.writable_paths:
            ensure_under(path, config.workspace_root)

    def test_config_rejects_writable_path_outside_workspace(self) -> None:
        mapping = self._mapping()
        mapping["workspace"]["outputs"] = str(self.inputs / "bad-output")
        with self.assertRaisesRegex(ValueError, "outside workspace_root"):
            WorkflowConfig.from_mapping(mapping).validate()

    def test_config_rejects_source_file_inside_writable_workspace(self) -> None:
        mapping = self._mapping()
        unsafe = self.workspace / "copied_source.tex"
        unsafe.write_text("unsafe", encoding="utf-8")
        mapping["input"]["manuscripts"][0] = str(unsafe)
        with self.assertRaisesRegex(ValueError, "inside writable workspace_root"):
            WorkflowConfig.from_mapping(mapping).validate()

    def test_utf8_path_text_io_round_trip(self) -> None:
        target = self.workspace / "memory" / "中文 空格.md"
        write_text(target, "证据内容")
        self.assertEqual(read_text(target), "证据内容")

    def test_source_manifest_hashes_required_inputs_and_reference_pdfs(self) -> None:
        config = WorkflowConfig.from_mapping(self._mapping())
        config.validate()
        entries = SourceValidator(config).build_manifest()
        paths = {entry["path"] for entry in entries}
        self.assertIn(str(self.paper1.resolve()), paths)
        self.assertIn(str(self.reference_pdf.resolve()), paths)
        kinds = {entry["path"]: entry["kind"] for entry in entries}
        self.assertEqual(kinds[str(self.reference_pdf.resolve())], "reference_pdf")
        self.assertTrue(all(entry["sha256"] for entry in entries))

    def test_checkpoint_round_trip_is_utf8_json(self) -> None:
        path = self.workspace / "memory" / "checkpoint.json"
        store = CheckpointStore(path)
        store.save({"status": "human_stop", "stop_reason": "需要人工判断"})
        loaded = store.load()
        self.assertEqual(loaded["stop_reason"], "需要人工判断")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["status"], "human_stop")


if __name__ == "__main__":
    unittest.main()
