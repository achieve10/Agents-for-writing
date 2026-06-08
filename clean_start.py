"""Clean start script — removes old checkpoint and drafts before fresh run."""

import shutil
from pathlib import Path

workspace = Path(__file__).parent
memory = workspace / "memory"
drafts = workspace / "drafts"
reports = workspace / "reports"

# Remove checkpoint (forces fresh start, no resume)
checkpoint = memory / "checkpoint.json"
if checkpoint.exists():
    checkpoint.unlink()
    print(f"Removed: {checkpoint}")

# Clean drafts directory
if drafts.exists():
    for f in drafts.iterdir():
        if f.is_file():
            f.unlink()
            print(f"Removed: {f.name}")

# Clean reports directory
if reports.exists():
    for f in reports.iterdir():
        if f.is_file():
            f.unlink()
            print(f"Removed: {f.name}")

# Clean old decision/dispute logs (keep source summaries)
for name in ["decision_log.md", "dispute_log.md", "unresolved_conflicts.md",
             "user_resolution_template.md", "skill_usage_log.md"]:
    p = memory / name
    if p.exists():
        p.unlink()
        print(f"Removed: {p.name}")

print("\nClean start ready. Run with --use-llm to begin fresh Phase 2.")
