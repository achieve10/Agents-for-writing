from __future__ import annotations

import tempfile
import unittest
import re
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import yaml

from paper_workflow.config import WorkflowConfig
from paper_workflow.graph import create_graph
from paper_workflow.literature import LiteratureProviderError, ReferenceRecord
from paper_workflow.llm import AnthropicCompatibleLLM, LLMConfigurationError, LLMRuntimeError
from paper_workflow.runtime import WorkflowRuntime
from run_workflow import main


THESIS_PROMPTS = (
    "source_reader.md",
    "reference_pdf_reader.md",
    "scene_analyst.md",
    "progression_mapper.md",
    "thesis_mainline_builder.md",
    "literature_agent.md",
    "literature_search_tool.md",
    "citation_bank_builder.md",
    "thesis_integration_agent.md",
    "outline_agent.md",
    "blueprint_agent.md",
    "chapter_writer.md",
    "chapter_reviewer.md",
    "academic_style_reviser.md",
    "proof_writer.md",
    "proof_verifier.md",
    "transition_writer.md",
    "experiment_summarizer.md",
    "evidence_bank_builder.md",
    "integrity_audit.md",
    "thesis_reviewer.md",
    "thesis_reviser.md",
    "logic_transfer_checker.md",
    "citation_checker.md",
)


class CLITests(unittest.TestCase):
    def _workspace(self, root: Path) -> Path:
        workspace = root / "_agent_workflow"
        (workspace / "agents").mkdir(parents=True)
        for name in THESIS_PROMPTS:
            (workspace / "agents" / name).write_text("# Prompt", encoding="utf-8")
        paper1 = root / "paper one.tex"
        paper2 = root / "paper two.tex"
        paper1.write_text("\\section{A}", encoding="utf-8")
        paper2.write_text("\\section{B}", encoding="utf-8")
        (root / "sim").mkdir()
        (root / "sim" / "run.m").write_text("% sim", encoding="utf-8")
        (root / "cankaowenxian").mkdir()
        (root / "cankaowenxian" / "10.pdf").write_bytes(b"%PDF-1.4\nreference")
        mapping = {
            "input_root": str(root),
            "workspace_root": str(workspace),
            "project": {"mode": "thesis_synthesis"},
            "input": {
                "manuscripts": [str(paper1), str(paper2)],
                "simulation_directories": [str(root / "sim")],
                "simulation_files": [],
                "reference_roots": [str(root / "cankaowenxian")],
            },
            "workspace": {
                "memory": str(workspace / "memory"),
                "drafts": str(workspace / "drafts"),
                "outputs": str(workspace / "outputs"),
                "reports": str(workspace / "reports"),
                "checkpoint": str(workspace / "memory" / "checkpoint.json"),
            },
            "outputs": {"tex": "thesis_draft.tex", "docx": "thesis_draft.docx"},
            "prompts": {"required": list(THESIS_PROMPTS)},
            "skills": {"roots": [], "agent_categories": {}},
            "latex_dependencies": {"allow_missing_figures": True},
            "literature": {"providers": []},
            "workflow": {
                "max_revision_rounds": 3,
                "require_new_research_contribution": False,
                "require_new_experiment": False,
                "forbid_fabricated_results": True,
                "forbid_fabricated_citations": True,
                "forbid_large_text_reuse": True,
            },
        }
        (workspace / "test_config.yaml").write_text(
            yaml.safe_dump(mapping, allow_unicode=True), encoding="utf-8"
        )
        return workspace

    def test_dry_run_initializes_phase_one_without_llm_or_network(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            code = main(["--config", str(workspace / "test_config.yaml"), "--dry-run"])
            self.assertEqual(code, 0)
            checkpoint = (workspace / "memory" / "checkpoint.json").read_text(encoding="utf-8")
            self.assertIn("phase_1_validated", checkpoint)
            self.assertFalse((workspace / "outputs" / "thesis_draft.docx").exists())
            self.assertTrue((workspace / "memory" / "reference_pdf_notes.md").exists())
            self.assertTrue((workspace / "reports" / "thesis_integration_report.md").exists())

    def test_dry_run_does_not_overwrite_existing_audit_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            (workspace / "reports").mkdir(parents=True, exist_ok=True)
            (workspace / "reports" / "citation_report.md").write_text(
                "# Citation Report\n\nStatus: FAIL\n", encoding="utf-8"
            )
            code = main(["--config", str(workspace / "test_config.yaml"), "--dry-run"])
            self.assertEqual(code, 0)
            self.assertIn(
                "Status: FAIL",
                (workspace / "reports" / "citation_report.md").read_text(encoding="utf-8"),
            )

    def test_human_stop_creates_resolution_template(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            runtime = WorkflowRuntime(WorkflowConfig.load(workspace / "test_config.yaml"))
            runtime.initialize({})
            state = runtime.human_stop({"citation_passed": False, "unresolved_conflicts": ["C1 unsupported"]})
            self.assertEqual(state["status"], "human_stop")
            self.assertIn(
                "Decision: [REQUIRED]",
                (workspace / "memory" / "user_resolution_template.md").read_text(encoding="utf-8"),
            )
            self.assertTrue((workspace / "memory" / "dispute_log.md").is_file())
            self.assertTrue((workspace / "memory" / "unresolved_conflicts.md").is_file())

    def test_successful_graph_node_persist_refreshes_resume_node(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            runtime = WorkflowRuntime(WorkflowConfig.load(workspace / "test_config.yaml"))
            state = {"status": "resuming", "resume_node": "source_reader"}
            runtime._persist(state, "thesis_mainline_builder", "Built thesis mainline.")
            checkpoint = runtime.checkpoints.load()
            self.assertEqual(checkpoint["resume_node"], "thesis_mainline_builder")

    def test_helper_node_persist_does_not_replace_resume_node(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            runtime = WorkflowRuntime(WorkflowConfig.load(workspace / "test_config.yaml"))
            state = {"status": "running", "resume_node": "source_reader"}
            runtime._persist(state, "resolve_latex_dependencies", "Resolved dependencies.")
            checkpoint = runtime.checkpoints.load()
            self.assertEqual(checkpoint["resume_node"], "source_reader")

    def test_persist_saves_checkpoint_before_decision_log(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            runtime = WorkflowRuntime(WorkflowConfig.load(workspace / "test_config.yaml"))
            state = {"status": "running", "resume_node": "source_reader"}
            with patch("paper_workflow.runtime.append_decision", side_effect=RuntimeError("log failed")):
                with self.assertRaisesRegex(RuntimeError, "log failed"):
                    runtime._persist(state, "thesis_mainline_builder", "Built thesis mainline.")
            checkpoint = runtime.checkpoints.load()
            self.assertEqual(checkpoint["resume_node"], "thesis_mainline_builder")

    def test_writer_and_reviewer_models_must_be_distinct_when_enforced(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env = Path(directory) / ".env.local"
            env.write_text(
                "LLM_BASE_URL=https://provider.example\n"
                "LLM_API_KEY=secret\n"
                "LLM_MODEL_CHAPTER_WRITER=same\n"
                "LLM_MODEL_THESIS_REVIEWER=same\n",
                encoding="utf-8",
            )
            with self.assertRaises(LLMConfigurationError):
                AnthropicCompatibleLLM(env).enforce_distinct_writer_reviewer()

    def test_llm_timeout_is_reported_as_workflow_error(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env = Path(directory) / ".env.local"
            env.write_text(
                "LLM_BASE_URL=https://provider.example\n"
                "LLM_API_KEY=secret\n"
                "LLM_TIMEOUT_SECONDS=240\n"
                "LLM_MODEL_THESIS_MAINLINE_BUILDER=model\n",
                encoding="utf-8",
            )

            def timeout_post(*_args, **kwargs):
                self.assertEqual(kwargs["timeout"], 240)
                import requests

                raise requests.ReadTimeout("read timed out")

            llm = AnthropicCompatibleLLM(env, post=timeout_post)
            with self.assertRaisesRegex(LLMRuntimeError, "timed out.*thesis_mainline_builder"):
                llm.generate("thesis_mainline_builder", "system", "task")

    def test_llm_endpoint_can_use_base_url_without_appending_v1_messages(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env = Path(directory) / ".env.local"
            env.write_text(
                "LLM_BASE_URL=https://token-plan-cn.xiaomimimo.com/anthropic\n"
                "LLM_API_KEY=secret\n"
                "LLM_MESSAGES_PATH=\n"
                "LLM_MODEL_THESIS_MAINLINE_BUILDER=model\n",
                encoding="utf-8",
            )
            seen = {}

            class Response:
                def raise_for_status(self) -> None:
                    return None

                def json(self) -> dict:
                    return {"content": [{"text": "ok"}]}

            def post(url, **_kwargs):
                seen["url"] = url
                return Response()

            llm = AnthropicCompatibleLLM(env, post=post)
            self.assertEqual(llm.generate("thesis_mainline_builder", "system", "task"), "ok")
            self.assertEqual(seen["url"], "https://token-plan-cn.xiaomimimo.com/anthropic")

    def test_invalid_json_response_is_reported_with_agent_context(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env = Path(directory) / ".env.local"
            env.write_text(
                "LLM_BASE_URL=https://provider.example\n"
                "LLM_API_KEY=secret\n"
                "LLM_MODEL_THESIS_REVIEWER=model\n",
                encoding="utf-8",
            )

            class Response:
                def raise_for_status(self) -> None:
                    return None

                def json(self) -> dict:
                    return {"content": [{"text": ""}]}

            llm = AnthropicCompatibleLLM(env, post=lambda *_args, **_kwargs: Response())
            with self.assertRaisesRegex(LLMRuntimeError, "Invalid JSON.*thesis_reviewer"):
                llm.generate_json("thesis_reviewer", "system", "task")

    def test_cli_prints_progress_for_dry_run_nodes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            output = StringIO()
            with redirect_stdout(output):
                code = main(["--config", str(workspace / "test_config.yaml"), "--dry-run"])
            self.assertEqual(code, 0)
            text = output.getvalue()
            self.assertIn("[initialize]", text)
            self.assertIn("[scan_sources]", text)
            self.assertIn("[dry_run]", text)


class _Provider:
    def search(self, _query: str) -> list[ReferenceRecord]:
        return [
            ReferenceRecord(
                key="chen2025secure",
                title="Verified prior art",
                authors=("Ada Chen",),
                year="2025",
                url="https://doi.org/10.1/example",
                identifier="10.1/example",
                provider="crossref",
            )
        ]


class _FailingProvider:
    def search(self, _query: str) -> list[ReferenceRecord]:
        raise LiteratureProviderError("arxiv", "429 Client Error")


class _LLM:
    def __init__(self, paper_path: str, integration: bool = True, review_passed: bool = True) -> None:
        self.paper_path = paper_path
        self.integration = integration
        self.review_passed = review_passed

    def generate(self, agent: str, _system: str, _task: str) -> str:
        draft = (
            "# 第1章 绪论\n\nA combined evaluation protocol is proposed. "
            f"[CLAIM C1|method|source:{self.paper_path}] "
            "The protocol is derived from the source formulation. \\cite{chen2025secure}\n\n"
            "# 第2章 文献综述\n\nVerified related work is summarized.\n\n"
            "# 第3章 Method-A算法\n\nThe deterministic method is described.\n\n"
            "# 第4章 S-Method-A算法\n\nThe stochastic method is described.\n\n"
            "# 第5章 仿真实验\n\nExisting simulation evidence is summarized without new numerical results.\n\n"
            "# 第6章 事件触发通信变体\n\nOnly source-supported variants are described.\n\n"
            "# 第7章 结论与展望\n\nThe thesis concludes with limitations."
        )
        if agent == "chapter_writer":
            heading_match = re.search(
                r"Start with exactly one section heading: `## (\d+\.\d+)\s+([^`]+)`",
                _task,
            )
            if heading_match:
                section_id = heading_match.group(1)
                title = heading_match.group(2).strip()
                subsection_ids = sorted(
                    set(
                        match
                        for match in re.findall(r"\b\d+\.\d+\.\d+\b", _task)
                        if match.startswith(section_id + ".")
                    )
                )
                subsections = "\n\n".join(
                    f"### {subsection_id} 子节\n\n经验证的中文内容。"
                    for subsection_id in subsection_ids
                )
                body = (
                    f"## {section_id} {title}\n\n"
                    f"[CLAIM C1|method|source:{self.paper_path}] 经验证的中文内容。"
                    "\\cite{chen2025secure}"
                )
                return body + (f"\n\n{subsections}" if subsections else "")

        values = {
            "source_reader": "Paper one summary\n--- PAPER 2 ---\nPaper two summary",
            "reference_pdf_reader": "Reference PDF notes.",
            "scene_analyst": "Venue analysis: standard thesis requirements.",
            "progression_mapper": "Paper two extends paper one.",
            "thesis_mainline_builder": "A coherent thesis mainline.",
            "literature": "Verified related-work note.",
            "literature_agent": "Verified related-work note.",
            "literature_search_tool": '{"relevant": true, "selected_refs": [], "need_more": false}',
            "citation_bank_builder": "| Candidate ID | BibTeX Key | Support Sentence |\n|---|---|---|\n| C1 | chen2025secure | The source supports the stated method assumption [chen2025secure] |",
            "outline_agent": "# Thesis\n\n## Chapter 1\n\n## Chapter 2",
            "blueprint_agent": "| Row ID | Manuscript Unit | Function | Motivation Link |\n|---|---|---|---|\n| R1 | Ch1 Intro | Motivation | Thesis mainline |",
            "transition_writer": "## 过渡：第一章到第二章\n\n前章结论引出后章问题。",
            "experiment_summarizer": "Existing simulation evidence is summarized without new numerical results.",
            "evidence_bank_builder": "| Evidence ID | Type | Description | Source | Key Numbers | Verified |\n|---|---|---|---|---|---|\n| E1 | convergence | MSE decreases | juhe.m | 0.01 | code |",
            "thesis_reviser": (
                "Reviewer Comment: R1\nResponse: Supported clarification attempted.\n"
                "Action: Revised text.\nStatus: accepted\n"
            ),
            "reviser": (
                "Reviewer Comment: R1\nResponse: Supported clarification attempted.\n"
                "Action: Revised text.\nStatus: accepted\n"
            ),
        }
        return values.get(agent, "Default response for " + agent)

    def generate_json(self, agent: str, _system: str, _task: str) -> dict:
        if agent == "thesis_integration_agent":
            return {"passed": self.integration, "issues": [], "unresolved": [] if self.integration else ["No coherent mainline"]}
        if agent == "chapter_reviewer":
            return {
                "passed": True,
                "mode": "content_review",
                "critical_issues": [],
                "repairable_issues": [],
                "protected_term_changes": [],
                "meaning_changes": [],
                "revision_instructions": [],
            }
        if agent == "citation_checker":
            return {"supported_claim_ids": ["C1"], "issues": []}
        if agent == "integrity_audit":
            return {"passed": True, "blocked": [], "warnings": [], "info": []}
        if agent == "logic_transfer_checker":
            return {"passed": True, "coverage": {"paper1": {"total": 10, "found": 10, "missing": []}, "paper2": {"total": 10, "found": 10, "missing": []}}, "issues": [], "critical_missing": []}
        if agent == "literature_search_tool":
            return {"relevant": True, "selected_refs": [], "need_more": False}
        return {"passed": self.review_passed, "issues": [], "unresolved": [] if self.review_passed else ["R1"]}


class _ThreeRoundLLM(_LLM):
    def generate_json(self, agent: str, system: str, task: str) -> dict:
        if agent == "thesis_reviewer":
            return {"passed": False, "issues": ["Still material"], "unresolved": []}
        return super().generate_json(agent, system, task)


class _BadReviserLLM(_LLM):
    def generate(self, agent: str, system: str, task: str) -> str:
        if agent == "thesis_reviser":
            return "Revised draft without the required response labels."
        return super().generate(agent, system, task)


class _FailingReviewerLLM(_LLM):
    def generate_json(self, agent: str, system: str, task: str) -> dict:
        if agent == "thesis_reviewer":
            raise LLMRuntimeError("LLM request failed for agent `thesis_reviewer`: proxy disconnected")
        return super().generate_json(agent, system, task)


class _SectionLoopLLM:
    def __init__(self, *, corrupt_style: bool = False) -> None:
        self.corrupt_style = corrupt_style
        self.writer_calls = 0
        self.style_calls = 0
        self.content_review_calls = 0
        self.fidelity_review_calls = 0
        self.writer_tasks: list[str] = []

    def generate(self, agent: str, _system: str, task: str) -> str:
        if agent == "chapter_writer":
            self.writer_calls += 1
            self.writer_tasks.append(task)
            detail = "说明不足。" if self.writer_calls == 1 else "该机制依据已验证证据说明参数处理过程。"
            return (
                "## 3.3 Method-X 防御层\n\n"
                "[CLAIM C3|method|source:paper1] "
                f"Method-A 在参数比例为 20% 时采用 $x_i^{{k+1}}=x_i^k-\\alpha g_i^k$。{detail}"
                "\\cite{chen2025secure}"
            )
        if agent == "academic_style_reviser":
            self.style_calls += 1
            original = task.split("=== APPROVED ORIGINAL SECTION ===\n", 1)[1].split(
                "\n=== PROTECTED CONTENT", 1
            )[0]
            if self.corrupt_style:
                return original.replace("Method-A", "Method")
            return original.replace("依据已验证证据说明", "基于已验证证据阐明")
        return "unused"

    def generate_json(self, agent: str, _system: str, task: str) -> dict:
        if agent != "chapter_reviewer":
            return {"passed": True}
        if "MODE: content_review" in task:
            self.content_review_calls += 1
            passed = self.content_review_calls > 1
            return {
                "passed": passed,
                "mode": "content_review",
                "critical_issues": [],
                "repairable_issues": [] if passed else ["技术作用机制说明不足"],
                "protected_term_changes": [],
                "meaning_changes": [],
                "revision_instructions": [] if passed else ["补充证据支持的作用机制解释"],
            }
        self.fidelity_review_calls += 1
        return {
            "passed": True,
            "mode": "semantic_fidelity_review",
            "critical_issues": [],
            "repairable_issues": [],
            "protected_term_changes": [],
            "meaning_changes": [],
            "revision_instructions": [],
        }


class _ContradictorySectionReviewerLLM(_SectionLoopLLM):
    def generate_json(self, agent: str, _system: str, task: str) -> dict:
        if agent == "chapter_reviewer" and "MODE: content_review" in task:
            self.content_review_calls += 1
            return {
                "passed": True,
                "mode": "content_review",
                "critical_issues": ["出现证据之外的实验结论"],
                "repairable_issues": [],
                "protected_term_changes": [],
                "meaning_changes": [],
                "revision_instructions": ["删除无证据结论"],
            }
        return super().generate_json(agent, _system, task)


class FullGraphRuntimeTests(CLITests):
    def _single_section_runtime(
        self,
        root: Path,
        llm: _SectionLoopLLM,
    ) -> tuple[WorkflowRuntime, Path]:
        workspace = self._workspace(root)
        config = WorkflowConfig.load(workspace / "test_config.yaml")
        runtime = WorkflowRuntime(config, llm_client=llm)
        runtime.CHAPTER_BATCHES = [
            {
                "name": "Ch3-3.3",
                "chapters": "Chapter 3 Section 3.3",
                "section_id": "3.3",
                "title": "Method-X 防御层",
                "instruction": "Write the Method-X section.",
            }
        ]
        return runtime, workspace

    def test_section_loop_rewrites_after_review_then_accepts_faithful_style_revision(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            llm = _SectionLoopLLM()
            runtime, workspace = self._single_section_runtime(Path(directory), llm)
            state = runtime._do_chapter_write(
                {
                    "writing_rationale_matrix": "3.3 应解释失效模式、过滤机制与适用边界。",
                    "context": {"references": [{"key": "chen2025secure"}]},
                }
            )

            self.assertEqual(llm.writer_calls, 2)
            self.assertEqual(llm.content_review_calls, 2)
            self.assertEqual(llm.style_calls, 1)
            self.assertEqual(llm.fidelity_review_calls, 1)
            self.assertEqual(state["section_polish_status"]["3.3"], "accepted")
            self.assertIn("基于已验证证据阐明", state["chapter_draft"])
            self.assertIn("依据已验证证据说明", state["approved_original_sections"]["3.3"])
            self.assertIn("基于已验证证据阐明", state["chapter_generation_memory"])
            self.assertTrue((workspace / "reports" / "section_review_report.md").exists())
            self.assertTrue((workspace / "reports" / "section_style_report.md").exists())

    def test_section_loop_retries_corrupt_style_twice_then_rolls_back(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            llm = _SectionLoopLLM(corrupt_style=True)
            runtime, _workspace = self._single_section_runtime(Path(directory), llm)
            llm.content_review_calls = 1
            state = runtime._do_chapter_write(
                {
                    "writing_rationale_matrix": "3.3 保留 Method-A 专有名词。",
                    "context": {"references": [{"key": "chen2025secure"}]},
                }
            )

            self.assertEqual(llm.style_calls, 2)
            self.assertEqual(llm.fidelity_review_calls, 0)
            self.assertEqual(state["section_polish_status"]["3.3"], "rolled_back")
            self.assertIn("Method-A", state["chapter_draft"])
            self.assertNotIn("BRO 在攻击", state["chapter_draft"])

    def test_section_writer_receives_writing_rationale_matrix(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            llm = _SectionLoopLLM()
            runtime, _workspace = self._single_section_runtime(Path(directory), llm)
            llm.content_review_calls = 1
            runtime._do_chapter_write(
                {
                    "writing_rationale_matrix": "RATIONALE-SENTINEL: 3.3 mechanism explanation.",
                    "context": {"references": [{"key": "chen2025secure"}]},
                }
            )

            self.assertIn("RATIONALE-SENTINEL", llm.writer_tasks[0])

    def test_section_review_cannot_pass_with_critical_issues(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            llm = _ContradictorySectionReviewerLLM()
            runtime, _workspace = self._single_section_runtime(Path(directory), llm)

            with self.assertRaisesRegex(LLMRuntimeError, "failed its output contract"):
                runtime._do_chapter_write(
                    {
                        "writing_rationale_matrix": "3.3 必须受证据约束。",
                        "context": {"references": [{"key": "chen2025secure"}]},
                    }
                )

            self.assertEqual(llm.content_review_calls, 3)

    def test_exporter_refuses_unapproved_or_failed_gate_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            config = WorkflowConfig.load(workspace / "test_config.yaml")
            runtime = WorkflowRuntime(config)
            state = runtime.exporter(
                {
                    "draft": "# Thesis\n\nUnsafe draft.",
                    "review_passed": True,
                    "integrity_passed": True,
                    "citation_passed": False,
                    "overlap_passed": True,
                    "logic_transfer_passed": True,
                    "final_editor_passed": True,
                }
            )
            self.assertEqual(state["status"], "human_stop")
            self.assertFalse((workspace / "outputs" / "thesis_draft.tex").exists())

    def test_final_editor_removes_workflow_artifacts_and_requires_all_chapters(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            config = WorkflowConfig.load(workspace / "test_config.yaml")
            runtime = WorkflowRuntime(config)
            draft = (
                "# 第1章 绪论\n\n## 1.1 研究背景及意义\n\n[CLAIM C1|method|source:paper1] 支撑句。\n\n"
                "## 1.2 相关综述\n\n### 1.2.1 方向一\n\n正文。\n\n### 1.2.2 方向二\n\n正文。\n\n### 1.2.3 不足\n\n正文。\n\n"
                "## 1.3 国内外研究现状\n\n### 1.3.1 方向一\n\n正文。\n\n### 1.3.2 方向二\n\n正文。\n\n### 1.3.3 不足\n\n正文。\n\n"
                "## 1.4 本文的主要工作\n\n正文。\n\n"
                "## Chapter Transitions\n\n# Chapter Transitions\n\n"
                "## Experiment Summary\n\n实验总结。\n"
                "# 第2章 文献综述\n\n## 2.1 主要符号\n\n正文。\n\n## 2.2 图论\n\n正文。\n\n## 2.3 定义\n\n正文。\n"
                "# 第3章 方法一\n\n"
                + "\n\n".join(f"## 3.{i} 标题\n\n正文。" for i in range(1, 7))
                + "\n\n# 第4章 方法二\n\n"
                + "\n\n".join(f"## 4.{i} 标题\n\n正文。" for i in range(1, 7))
                + "\n\n# 第5章 统一实验分析\n\n"
                + "\n\n".join(f"## 5.{i} 标题\n\n正文。" for i in range(1, 7))
                + "\n\n# 第6章 部署与实用考量\n\n"
                + "\n\n".join(f"## 6.{i} 标题\n\n正文。" for i in range(1, 7))
                + "\n\n# 第7章 结论\n\n## 7.1 工作总结\n\n正文。\n\n"
                "## 7.2 研究局限\n\n正文。\n\n## 7.3 未来工作\n\n正文。\n"
            )
            draft = draft.replace(
                "## 3.2 标题\n\n正文。",
                "## 3.2 标题\n\n### 3.2.1 子节\n\n正文。\n\n### 3.2.2 子节\n\n正文。\n\n### 3.2.3 子节\n\n正文。",
            )
            draft = draft.replace(
                "## 4.2 标题\n\n正文。",
                "## 4.2 标题\n\n### 4.2.1 子节\n\n正文。\n\n### 4.2.2 子节\n\n正文。",
            )
            draft = draft.replace(
                "## 5.2 标题\n\n正文。",
                "## 5.2 标题\n\n### 5.2.1 子节\n\n正文。\n\n### 5.2.2 子节\n\n正文。",
            )
            draft = draft.replace(
                "## 6.2 标题\n\n正文。",
                "## 6.2 标题\n\n### 6.2.1 子节\n\n正文。\n\n### 6.2.2 子节\n\n正文。",
            )
            state = runtime.final_editor({"draft": draft})
            self.assertTrue(state["final_editor_passed"])
            self.assertNotIn("[CLAIM", state["draft"])
            self.assertNotIn("Chapter Transitions", state["draft"])
            self.assertNotIn("Experiment Summary", state["draft"])

    def test_final_editor_blocks_incomplete_delivery_draft(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            config = WorkflowConfig.load(workspace / "test_config.yaml")
            runtime = WorkflowRuntime(config)
            state = runtime.final_editor({"draft": "# 第1章 绪论\n\n正文。"})
            self.assertFalse(state["final_editor_passed"])
            self.assertIn("Missing required chapter", state["unresolved_conflicts"][0])

    def test_final_editor_blocks_missing_canonical_content_sections(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            config = WorkflowConfig.load(workspace / "test_config.yaml")
            runtime = WorkflowRuntime(config)
            draft = "\n\n".join(
                [
                    "# 第1章 绪论\n\n## 1.1 研究背景及意义\n\n正文。",
                    "# 第2章 预备知识\n\n## 2.1 主要符号\n\n正文。",
                    "# 第3章 方法一\n\n" + "\n\n".join(f"## 3.{i} 标题\n\n正文。" for i in range(1, 7)),
                    "# 第4章 方法二\n\n" + "\n\n".join(f"## 4.{i} 标题\n\n正文。" for i in range(1, 7)),
                    "# 第5章 统一实验分析\n\n## 5.1 引言\n\n正文。\n\n## 5.3 对比\n\n正文。",
                    "# 第6章 部署与实用考量\n\n" + "\n\n".join(f"## 6.{i} 标题\n\n正文。" for i in range(1, 7)),
                    "# 第7章 结论\n\n## 7.1 工作总结\n\n正文。",
                ]
            )

            state = runtime.final_editor({"draft": draft})

            self.assertFalse(state["final_editor_passed"])
            self.assertTrue(any("5.2" in issue for issue in state["unresolved_conflicts"]))

    def test_chapter_writer_uses_evidence_constrained_section_tasks(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            config = WorkflowConfig.load(workspace / "test_config.yaml")
            prompts: list[str] = []

            class CapturingLLM(_LLM):
                def generate(self, agent: str, system: str, task: str) -> str:
                    if agent == "chapter_writer":
                        prompts.append(task)
                        return "# 第1章 绪论\n\n正文。"
                    return super().generate(agent, system, task)

            runtime = WorkflowRuntime(config, llm_client=CapturingLLM(str(config.manuscripts[0])))
            runtime.CHAPTER_BATCHES = [
                {
                    "name": "Ch1-Intro-1.1",
                    "chapters": "Chapter 1 Section 1.1",
                    "instruction": "Write only section 1.1.",
                    "required_evidence": ["source_notes", "citation_support_bank"],
                }
            ]
            runtime._do_chapter_write(
                {
                    "outline": "## 1.1 背景",
                    "source_notes": "verified source",
                    "citation_support_bank": "verified citation",
                }
            )
            self.assertEqual(len(prompts), 1)
            self.assertIn("Write ONLY this bounded unit", prompts[0])
            self.assertIn("Allowed evidence anchors", prompts[0])
            self.assertIn("Do not add new claims", prompts[0])

    def test_default_chapter_batches_are_section_level(self) -> None:
        section_batches = [
            batch for batch in WorkflowRuntime.CHAPTER_BATCHES
            if "Section" in batch["chapters"] or "." in batch["chapters"]
        ]
        self.assertGreaterEqual(len(WorkflowRuntime.CHAPTER_BATCHES), 20)
        self.assertEqual(len(section_batches), len(WorkflowRuntime.CHAPTER_BATCHES))

    def test_default_chapter_batches_follow_canonical_content_chapter_contract(self) -> None:
        section_ids = {
            batch["section_id"]
            for batch in WorkflowRuntime.CHAPTER_BATCHES
            if batch.get("section_id")
        }
        for chapter in range(3, 7):
            for section in range(1, 7):
                self.assertIn(f"{chapter}.{section}", section_ids)

        chapter_five = [
            batch
            for batch in WorkflowRuntime.CHAPTER_BATCHES
            if batch.get("section_id", "").startswith("5.")
        ]
        self.assertEqual(len(chapter_five), 6)
        self.assertTrue(
            any(
                batch["section_id"] == "5.5" and batch["title"] == "仿真验证"
                for batch in chapter_five
            )
        )

    def test_chapter_writer_retries_rejects_off_topic_output_and_only_memorizes_valid_section(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            config = WorkflowConfig.load(workspace / "test_config.yaml")
            responses = iter(
                [
                    "# 无关主题分析\n\n"
                    "## 2. 无关主题结果（PrivateDataset-X）\n\n"
                    "PrivateMethod-Y 与 PrivateEncoding-Z。",
                    "## 5.2 系统模型和问题描述\n\n"
                    "### 5.2.1 统一实验平台\n\n本文定义统一比较平台。\n\n"
                    "### 5.2.2 比较问题描述\n\n本文比较各算法的精度与开销。",
                ]
            )

            class RetryingLLM(_LLM):
                def generate(self, agent: str, system: str, task: str) -> str:
                    if agent == "chapter_writer":
                        return next(responses)
                    return super().generate(agent, system, task)

            runtime = WorkflowRuntime(config, llm_client=RetryingLLM(str(config.manuscripts[0])))
            runtime.CHAPTER_BATCHES = [
                {
                    "name": "Ch5-5.2",
                    "chapters": "Chapter 5 Section 5.2",
                    "section_id": "5.2",
                    "title": "系统模型和问题描述",
                    "required_subsections": ["5.2.1", "5.2.2"],
                    "forbidden_terms": ["PrivateDataset-X", "PrivateMethod-Y", "PrivateEncoding-Z"],
                    "instruction": "Write section 5.2 系统模型和问题描述.",
                }
            ]

            state = runtime._do_chapter_write({"outline": "## 5.2 系统模型和问题描述"})

            self.assertNotIn("PrivateDataset-X", state["chapter_draft"])
            self.assertIn("## 5.2 系统模型和问题描述", state["chapter_draft"])
            memory = (workspace / "memory" / "chapter_generation_memory.md").read_text(encoding="utf-8")
            self.assertNotIn("PrivateDataset-X", memory)
            self.assertIn("统一实验平台", memory)

    def test_chapter_writer_records_and_injects_generation_memory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            config = WorkflowConfig.load(workspace / "test_config.yaml")
            prompts: list[str] = []

            class MemoryLLM(_LLM):
                def generate(self, agent: str, system: str, task: str) -> str:
                    if agent == "chapter_writer":
                        prompts.append(task)
                        if len(prompts) == 1:
                            return "# 第1章 绪论\n\n## 1.1 研究背景\n\nMethod-X背景已经写过。"
                        return "## 1.2 研究挑战\n\n避免重复Method-X背景，转向挑战。"
                    return super().generate(agent, system, task)

            runtime = WorkflowRuntime(config, llm_client=MemoryLLM(str(config.manuscripts[0])))
            runtime.CHAPTER_BATCHES = [
                {"name": "Ch1-1.1", "chapters": "Chapter 1 Section 1.1", "instruction": "Write 1.1."},
                {"name": "Ch1-1.2", "chapters": "Chapter 1 Section 1.2", "instruction": "Write 1.2."},
            ]
            state = runtime._do_chapter_write({"outline": "## 1.1\n## 1.2"})

            memory_path = workspace / "memory" / "chapter_generation_memory.md"
            self.assertTrue(memory_path.exists())
            memory_text = memory_path.read_text(encoding="utf-8")
            self.assertIn("Ch1-1.1", memory_text)
            self.assertIn("Method-X背景已经写过", memory_text)
            self.assertIn("Already written section memory", prompts[1])
            self.assertIn("Ch1-1.1", prompts[1])
            self.assertIn("chapter_generation_memory", state)

    def test_full_gated_graph_exports_only_after_all_checks_pass(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            config = WorkflowConfig.load(workspace / "test_config.yaml")
            runtime = WorkflowRuntime(config, llm_client=_LLM(str(config.manuscripts[0])), providers={"crossref": _Provider()})
            state = create_graph(runtime).invoke({}, config={"recursion_limit": 60})
            self.assertEqual(state["status"], "manuscript_generated")
            self.assertTrue((workspace / "outputs" / "thesis_draft.tex").is_file())
            self.assertTrue((workspace / "outputs" / "thesis_draft.docx").is_file())
            self.assertIn("supported", (workspace / "memory" / "claim_source_matrix.md").read_text(encoding="utf-8"))

    def test_literature_provider_rate_limit_is_logged_and_other_provider_continues(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            config = WorkflowConfig.load(workspace / "test_config.yaml")
            runtime = WorkflowRuntime(
                config,
                llm_client=_LLM(str(config.manuscripts[0])),
                providers={"arxiv": _FailingProvider(), "crossref": _Provider()},
            )
            state = runtime.initialize({})
            state["research_question"] = "robust distributed estimation"
            state = runtime.search_literature(state)
            self.assertIn("chen2025secure", state["bibtex"])
            decision_log = (workspace / "memory" / "decision_log.md").read_text(encoding="utf-8")
            self.assertIn("arxiv provider skipped", decision_log)

    def test_thesis_integration_failure_stops_without_thesis_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            config = WorkflowConfig.load(workspace / "test_config.yaml")
            runtime = WorkflowRuntime(config, llm_client=_LLM(str(config.manuscripts[0]), integration=False), providers={})
            state = create_graph(runtime).invoke({}, config={"recursion_limit": 30})
            self.assertEqual(state["status"], "human_stop")
            self.assertTrue((workspace / "reports" / "thesis_integration_report.md").exists())
            self.assertFalse((workspace / "outputs" / "thesis_draft.tex").exists())

    def test_resume_accepts_completed_human_resolution(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            config = WorkflowConfig.load(workspace / "test_config.yaml")
            runtime = WorkflowRuntime(config)
            runtime.initialize({})
            runtime.human_stop({"citation_passed": False, "unresolved_conflicts": ["C1"]})
            template = workspace / "memory" / "user_resolution_template.md"
            template.write_text(
                template.read_text(encoding="utf-8").replace("[REQUIRED]", "Use provided source evidence"),
                encoding="utf-8",
            )
            state = runtime.prepare_resume()
            self.assertEqual(state["resume_node"], "citation_check")

    def test_graph_human_stop_preserves_resume_target(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            config = WorkflowConfig.load(workspace / "test_config.yaml")
            runtime = WorkflowRuntime(
                config,
                llm_client=_LLM(str(config.manuscripts[0]), review_passed=False),
                providers={"crossref": _Provider()},
            )
            state = create_graph(runtime).invoke({}, config={"recursion_limit": 60})
            self.assertEqual(state["status"], "human_stop")
            template = workspace / "memory" / "user_resolution_template.md"
            template.write_text(
                template.read_text(encoding="utf-8").replace("[REQUIRED]", "Resolve reviewer dispute"),
                encoding="utf-8",
            )
            resumed = WorkflowRuntime(config).prepare_resume()
            self.assertEqual(resumed["resume_node"], "thesis_reviewer")

    def test_resume_rejects_checkpoint_from_different_chapter_contract(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            config = WorkflowConfig.load(workspace / "test_config.yaml")
            runtime = WorkflowRuntime(config)
            runtime.checkpoints.save(
                {
                    "status": "llm_error",
                    "phase": "phase_2",
                    "resume_node": "chapter_writer",
                    "chapter_contract_fingerprint": "obsolete-contract",
                }
            )

            with self.assertRaisesRegex(ValueError, "chapter contract"):
                runtime.prepare_resume()

    def test_transition_writer_preserves_existing_chapter_body(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            config = WorkflowConfig.load(workspace / "test_config.yaml")
            case = self

            class TransitionOnlyLLM:
                def generate(self, agent: str, _system: str, _task: str) -> str:
                    case.assertEqual(agent, "transition_writer")
                    return "Chapter 1 to Chapter 2 transition only."

            runtime = WorkflowRuntime(config, llm_client=TransitionOnlyLLM())
            chapter_body = (
                "# Chapter 1\n\n"
                "[CLAIM C1|method|source:source.tex] "
                "The main body claim is supported. \\cite{chen2025secure}"
            )

            state = runtime.transition_writer({"status": "running", "chapter_draft": chapter_body})

            self.assertIn(chapter_body, state["chapter_draft"])
            self.assertIn("Chapter 1 to Chapter 2 transition only.", state["chapter_draft"])

    def test_transition_writer_never_replaces_body_when_claim_ids_match(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            config = WorkflowConfig.load(workspace / "test_config.yaml")

            class ClaimEchoTransitionLLM:
                def generate(self, agent: str, _system: str, _task: str) -> str:
                    self_agent = agent
                    if self_agent != "transition_writer":
                        raise AssertionError(self_agent)
                    return "[CLAIM C1|method|source:paper1] 仅返回过渡段。"

            runtime = WorkflowRuntime(config, llm_client=ClaimEchoTransitionLLM())
            chapter_body = (
                "## 1.1 研究背景及意义\n\n"
                "[CLAIM C1|method|source:paper1] 完整正文必须保留。\n\n"
                "## 1.2 相关综述\n\n第二节正文。"
            )

            state = runtime.transition_writer({"status": "running", "chapter_draft": chapter_body})

            self.assertIn("## 1.1 研究背景及意义", state["chapter_draft"])
            self.assertIn("## 1.2 相关综述", state["chapter_draft"])
            self.assertIn("仅返回过渡段", state["chapter_draft"])

    def test_dynamic_literature_revision_preserves_existing_chapter_body(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            config = WorkflowConfig.load(workspace / "test_config.yaml")

            class PartialRevisionLLM:
                def generate(self, agent: str, _system: str, _task: str) -> str:
                    if agent == "chapter_writer":
                        return "Use the verified reference here: \\cite{verified2026}."
                    return ""

            runtime = WorkflowRuntime(config, llm_client=PartialRevisionLLM())
            original = (
                "# Chapter 1\n\n"
                "[CLAIM C1|method|source:source.tex] "
                "The full chapter body must remain. [LIT_SEARCH: robust optimization]"
            )

            def write_original(state: dict) -> dict:
                state["chapter_draft"] = original
                return state

            def add_reference(state: dict) -> dict:
                state.setdefault("context", {})["references"] = [
                    {
                        "key": "verified2026",
                        "title": "Verified Reference",
                        "authors": ["Ada Chen"],
                        "year": "2026",
                        "url": "https://example.com",
                        "identifier": "10/example",
                        "provider": "test",
                        "verified": True,
                    }
                ]
                return state

            runtime._do_chapter_write = write_original
            runtime.dynamic_literature_search = add_reference

            state = runtime.chapter_writer_with_dynamic_lit({"status": "running"})

            self.assertIn("[CLAIM C1|method|source:source.tex]", state["chapter_draft"])
            self.assertIn("The full chapter body must remain.", state["chapter_draft"])
            self.assertIn("\\cite{verified2026}", state["chapter_draft"])

    def test_llm_runtime_failure_records_resume_node_before_raising(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            config = WorkflowConfig.load(workspace / "test_config.yaml")
            runtime = WorkflowRuntime(
                config,
                llm_client=_FailingReviewerLLM(str(config.manuscripts[0])),
                providers={"crossref": _Provider()},
            )
            with self.assertRaisesRegex(LLMRuntimeError, "thesis_reviewer"):
                create_graph(runtime).invoke({}, config={"recursion_limit": 60})
            checkpoint = runtime.checkpoints.load()
            self.assertEqual(checkpoint["status"], "llm_error")
            self.assertEqual(checkpoint["resume_node"], "thesis_reviewer")
            self.assertIn("proxy disconnected", checkpoint["stop_reason"])
            resumed = WorkflowRuntime(config).prepare_resume()
            self.assertEqual(resumed["resume_node"], "thesis_reviewer")

    def test_graph_can_resume_from_source_reader_after_llm_error(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            config = WorkflowConfig.load(workspace / "test_config.yaml")
            runtime = WorkflowRuntime(
                config,
                llm_client=_LLM(str(config.manuscripts[0])),
                providers={"crossref": _Provider()},
            )
            state = create_graph(runtime).invoke(
                {"status": "resuming", "resume_node": "source_reader", "revision_round": 0},
                config={"recursion_limit": 60},
            )
            self.assertEqual(state["status"], "manuscript_generated")

    def test_reviser_response_without_required_structure_is_marked_unresolved(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            config = WorkflowConfig.load(workspace / "test_config.yaml")
            runtime = WorkflowRuntime(config, llm_client=_BadReviserLLM(str(config.manuscripts[0])))
            state = runtime.revise_draft({"draft": "Draft", "review_report": "Issue", "revision_round": 1})
            self.assertTrue(state["unresolved_conflicts"])

    def test_review_loop_allows_three_revisions_before_human_stop(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            workspace = self._workspace(Path(directory))
            config = WorkflowConfig.load(workspace / "test_config.yaml")
            runtime = WorkflowRuntime(
                config, llm_client=_ThreeRoundLLM(str(config.manuscripts[0])), providers={"crossref": _Provider()}
            )
            state = create_graph(runtime).invoke({}, config={"recursion_limit": 80})
            self.assertEqual(state["status"], "human_stop")
            self.assertEqual(state["revision_round"], 3)


if __name__ == "__main__":
    unittest.main()
