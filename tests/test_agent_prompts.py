from __future__ import annotations

import unittest
from pathlib import Path

from paper_workflow.runtime import WorkflowRuntime


class AgentPromptContractTests(unittest.TestCase):
    ROOT = Path(__file__).resolve().parents[1] / "agents"

    def assert_prompt_contains(self, name: str, *markers: str) -> None:
        text = (self.ROOT / name).read_text(encoding="utf-8")
        for marker in markers:
            with self.subTest(prompt=name, marker=marker):
                self.assertIn(marker, text)

    def test_chapter_writer_requires_evidence_bounded_expansion(self) -> None:
        self.assert_prompt_contains(
            "chapter_writer.md",
            "证据约束扩写",
            "不得为了增加篇幅",
            "writing rationale matrix",
        )

    def test_chapter_reviewer_defines_both_review_modes_and_json_contract(self) -> None:
        self.assert_prompt_contains(
            "chapter_reviewer.md",
            "content_review",
            "semantic_fidelity_review",
            "protected_term_changes",
            "revision_instructions",
        )

    def test_style_reviser_protects_technical_content(self) -> None:
        self.assert_prompt_contains(
            "academic_style_reviser.md",
            "克制修改",
            "不得修改",
            "公式",
            "引用键",
            "专有名词",
        )

    def test_whole_thesis_review_and_revision_prompts_are_actionable(self) -> None:
        self.assert_prompt_contains(
            "thesis_reviewer.md",
            "结构性缺陷",
            "可修订问题",
            "具体到章节",
        )
        self.assert_prompt_contains(
            "thesis_reviser.md",
            "不得修改未被审稿意见涉及",
            "Reviewer Comment:",
            "Status:",
        )
        self.assert_prompt_contains(
            "logic_transfer_checker.md",
            "逻辑红线",
            "术语一致性",
            "结论强度",
        )

    def test_runtime_writing_rules_keep_claim_markers_for_later_audit(self) -> None:
        self.assertNotIn(
            "正文中不得出现：\n- [CLAIM ...]",
            WorkflowRuntime.WRITING_RULES,
        )
        self.assertIn("证据审计前必须保留", WorkflowRuntime.WRITING_RULES)


if __name__ == "__main__":
    unittest.main()
