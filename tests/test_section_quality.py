from __future__ import annotations

import unittest

from paper_workflow.section_quality import compare_protected_content, snapshot_protected_content


class SectionQualityTests(unittest.TestCase):
    ORIGINAL = (
        "## 3.3 Method-X 防御层\n\n"
        "[CLAIM C3|method|source:paper1] Method-A 在参数比例为 20% 时使用 "
        "$x_i^{k+1}=x_i^k-\\alpha g_i^k$，误差下降至 $10^{-3}$。"
        "\\cite{chen2025secure}\n"
    )

    def test_prose_only_revision_preserves_protected_content(self) -> None:
        revised = (
            "## 3.3 Method-X 防御层\n\n"
            "[CLAIM C3|method|source:paper1] 当参数比例为 20% 时，Method-A 采用 "
            "$x_i^{k+1}=x_i^k-\\alpha g_i^k$，并使误差下降至 $10^{-3}$。"
            "\\cite{chen2025secure}\n"
        )

        result = compare_protected_content(
            snapshot_protected_content(self.ORIGINAL),
            revised,
        )

        self.assertTrue(result.passed)
        self.assertEqual(result.issues, ())

    def test_changed_heading_term_formula_number_or_citation_is_rejected(self) -> None:
        changes = {
            "heading": self.ORIGINAL.replace("## 3.3", "## 3.4"),
            "term": self.ORIGINAL.replace("Method-A", "Method-B"),
            "formula": self.ORIGINAL.replace("\\alpha", "\\beta"),
            "number": self.ORIGINAL.replace("20%", "30%"),
            "citation": self.ORIGINAL.replace("chen2025secure", "other2025"),
        }

        for name, revised in changes.items():
            with self.subTest(name=name):
                result = compare_protected_content(
                    snapshot_protected_content(self.ORIGINAL),
                    revised,
                )
                self.assertFalse(result.passed)
                self.assertTrue(result.issues)

    def test_protected_snapshot_tracks_claim_markers_and_reference_labels(self) -> None:
        original = self.ORIGINAL + "\n图3.2、定理3.1和算法2给出了对应结果。"
        snapshot = snapshot_protected_content(original)

        self.assertIn("[CLAIM C3|method|source:paper1]", snapshot.claim_markers)
        self.assertIn("图3.2", snapshot.references)
        self.assertIn("定理3.1", snapshot.references)
        self.assertIn("算法2", snapshot.references)


if __name__ == "__main__":
    unittest.main()
