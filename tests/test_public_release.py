from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.check_public_release import scan


class PublicReleaseScanTests(unittest.TestCase):
    def test_detects_private_config_secret_and_user_path(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            env = root / ".env.local"
            env.write_text(
                "LLM_API_KEY=" + "sk_" + "private_value_123456789\n"
                "SOURCE=C:" + "\\Users\\private-name\\paper.tex\n",
                encoding="utf-8",
            )
            with patch("scripts.check_public_release.candidate_files", return_value=[env]):
                issues = scan(root)

            self.assertTrue(any("private configuration" in issue for issue in issues))
            self.assertTrue(any("Windows user path" in issue for issue in issues))
            self.assertTrue(any("secret" in issue.lower() for issue in issues))

    def test_allows_public_examples_and_supports_denied_terms(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            example = root / ".env.local.example"
            example.write_text(
                "LLM_API_KEY=replace-with-local-secret\n"
                "LLM_BASE_URL=https://provider.example\n",
                encoding="utf-8",
            )
            readme = root / "README.md"
            readme.write_text("Generic workflow documentation.", encoding="utf-8")
            with patch(
                "scripts.check_public_release.candidate_files",
                return_value=[example, readme],
            ):
                self.assertEqual(scan(root), [])
                self.assertTrue(scan(root, ("workflow documentation",)))


if __name__ == "__main__":
    unittest.main()
