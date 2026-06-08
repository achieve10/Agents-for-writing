from __future__ import annotations

import argparse
import io
import os
import sys
from pathlib import Path

# Ensure UTF-8 output on Windows to avoid GBK encoding errors with Unicode characters
if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")

from paper_workflow.config import WorkflowConfig
from paper_workflow.graph import create_graph
from paper_workflow.llm import AnthropicCompatibleLLM
from paper_workflow.runtime import WorkflowRuntime


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Standalone research-critique-revision manuscript workflow."
    )
    parser.add_argument("--config", type=Path, default=Path("config.yaml"))
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="Validate Phase 1 setup without LLM/network.")
    mode.add_argument("--use-llm", action="store_true", help="Run Phase 2 manuscript generation.")
    parser.add_argument("--resume", action="store_true", help="Resume a human-stopped Phase 2 run.")
    parser.add_argument("--env-file", type=Path, default=Path(".env.local"))
    parser.add_argument("--verbose", action="store_true", help="Print detailed node and provider progress.")
    return parser


def print_progress(node: str, detail: str) -> None:
    print(f"[{node}] {detail}", flush=True)


def run(args: argparse.Namespace) -> int:
    config = WorkflowConfig.load(args.config.resolve())
    if args.dry_run:
        runtime = WorkflowRuntime(config, dry_run=True, progress=print_progress, verbose=args.verbose)
        create_graph(runtime)
        state = runtime.run_dry_run()
        print(f"Phase 1 validation complete: {state['status']}.")
        print("No manuscript was generated; run Phase 2 deliberately with --use-llm.")
        return 0
    llm = AnthropicCompatibleLLM(args.env_file.resolve())
    if config.require_distinct_writer_reviewer:
        llm.enforce_distinct_writer_reviewer()
    runtime = WorkflowRuntime(config, llm_client=llm, progress=print_progress, verbose=args.verbose)
    graph = create_graph(runtime)
    state = runtime.prepare_resume() if args.resume else {}
    final = graph.invoke(state, config={"recursion_limit": 80})
    print(f"Phase 2 workflow status: {final.get('status', 'unknown')}.")
    if final.get("status") == "manuscript_generated":
        print(f"LaTeX output: {final.get('final_tex_path')}")
        print(f"Word output: {final.get('final_docx_path')}")
    else:
        print(f"Stop reason: {final.get('stop_reason', 'See generated artifacts.')}")
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        return run(build_parser().parse_args(argv))
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"Workflow error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
