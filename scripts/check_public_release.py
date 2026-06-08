from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path


BLOCKED_NAMES = {
    ".env",
    ".env.local",
    "config.yaml",
    "config.local.yaml",
    "config.private.yaml",
}
BLOCKED_SUFFIXES = {
    ".bib",
    ".csv",
    ".doc",
    ".docx",
    ".jpeg",
    ".jpg",
    ".m",
    ".mat",
    ".pdf",
    ".pem",
    ".pfx",
    ".png",
    ".tex",
    ".xlsx",
}
TEXT_PATTERNS = {
    "Windows user path": re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+(?!\.\.\.)[^\\/\s]+", re.I),
    "Unix home path": re.compile(r"/(?:home|Users)/(?!\.\.\.)[^/\s]+"),
    "private API key assignment": re.compile(
        r"(?m)^\s*(?:LLM_API_KEY|API_KEY|SECRET|TOKEN|PASSWORD)\s*=\s*"
        r"(?!replace-|your-|example|<|\$\{|$)(\S+)"
    ),
    "common secret token": re.compile(r"\b(?:sk|ghp|github_pat)_[A-Za-z0-9_-]{16,}\b"),
}


def candidate_files(root: Path) -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return [root / line for line in result.stdout.splitlines() if line.strip()]


def scan(root: Path, denied_terms: tuple[str, ...] = ()) -> list[str]:
    issues: list[str] = []
    for path in candidate_files(root):
        relative = path.relative_to(root).as_posix()
        if path.name in BLOCKED_NAMES:
            issues.append(f"{relative}: private configuration file is included")
        if path.suffix.lower() in BLOCKED_SUFFIXES:
            issues.append(f"{relative}: research material or secret-bearing file type is included")
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for label, pattern in TEXT_PATTERNS.items():
            if pattern.search(text):
                issues.append(f"{relative}: {label}")
        folded = text.casefold()
        for term in denied_terms:
            if term.casefold() in folded:
                issues.append(f"{relative}: denied private term `{term}`")
    return sorted(set(issues))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scan Git candidate files before public release.")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--deny-term",
        action="append",
        default=[],
        help="Fail when a private project term appears; may be supplied multiple times.",
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()
    issues = scan(root, tuple(args.deny_term))
    if issues:
        print("Public release scan failed:", file=sys.stderr)
        for issue in issues:
            print(f"- {issue}", file=sys.stderr)
        return 1
    print(f"Public release scan passed: {len(candidate_files(root))} Git candidate files checked.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
