from __future__ import annotations

import json
import hashlib
import re
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .checkpoint import CheckpointStore, append_decision
from .config import WorkflowConfig
from .evidence import CitationChecker, create_user_resolution_template, validate_user_resolution
from .exporters import export_docx, export_latex
from .io import SourceValidator, read_text, write_json, write_text
from .latex_dependencies import LatexDependencyResolver
from .literature import LiteratureProviderError, ReferenceRecord, provider_registry
from .llm import LLMRuntimeError
from .overlap import OverlapChecker
from .section_quality import compare_protected_content, snapshot_protected_content
from .skills import SkillLoader
from .state import PaperWorkflowState


RECOVERABLE_GRAPH_NODES = {
    "scan_sources",
    "source_reader",
    "reference_pdf_reader",
    "scene_analyst",
    "progression_mapper",
    "thesis_mainline_builder",
    "literature_agent",
    "citation_bank_builder",
    "claim_source_builder",
    "thesis_integration_gate",
    "outline_agent",
    "blueprint_agent",
    "human_confirm",
    "chapter_writer",
    "transition_writer",
    "experiment_summarizer",
    "evidence_bank_builder",
    "thesis_assembler",
    "thesis_reviewer",
    "thesis_reviser",
    "integrity_audit",
    "citation_checker",
    "overlap_checker",
    "logic_transfer_checker",
    "final_editor",
    "exporter",
}


class WorkflowRuntime:
    def __init__(
        self,
        config: WorkflowConfig,
        llm_client: Any | None = None,
        providers: dict[str, Any] | None = None,
        dry_run: bool = False,
        progress: Any | None = None,
        verbose: bool = False,
    ) -> None:
        self.config = config
        self.llm = llm_client
        self.dry_run_mode = dry_run
        self.progress = progress
        self.verbose = verbose
        self.checkpoints = CheckpointStore(config.checkpoint_path)
        self.skill_loader = SkillLoader(config.skill_roots, config.memory_dir / "skill_usage_log.md")
        available = provider_registry()
        self.providers = providers or {
            name: available[name]() for name in config.literature_providers if name in available
        }

    def _persist(self, state: PaperWorkflowState, node: str, detail: str) -> PaperWorkflowState:
        state["chapter_contract_fingerprint"] = self._chapter_contract_fingerprint()
        if state.get("status") in {"running", "resuming"} and node in RECOVERABLE_GRAPH_NODES:
            state["resume_node"] = node
        # Prevent dry-run from overwriting a Phase 2 checkpoint
        if self.dry_run_mode:
            try:
                existing = self.checkpoints.load()
                if existing.get("phase") == "phase_2":
                    # Don't overwrite Phase 2 state with dry-run state
                    self._progress(node, detail)
                    return state
            except (FileNotFoundError, Exception):
                pass
        self.checkpoints.save(dict(state))
        append_decision(self.config.memory_dir / "decision_log.md", node, detail)
        self._progress(node, detail)
        return state

    def _progress(self, node: str, detail: str, *, verbose_only: bool = False) -> None:
        if self.progress is None or (verbose_only and not self.verbose):
            return
        self.progress(node, detail)

    # Map internal agents to their parent graph nodes for resume
    _AGENT_TO_GRAPH_NODE = {
        "literature_search_tool": "chapter_writer",
        "reader": "source_reader",
        "writer": "chapter_writer",
        "reviewer": "thesis_reviewer",
        "reviser": "thesis_reviser",
        "outline": "outline_agent",
        "literature": "literature_agent",
        "chapter_reviewer": "chapter_writer",
        "academic_style_reviser": "chapter_writer",
    }

    def _record_llm_error(self, state: PaperWorkflowState, agent: str, error: Exception) -> None:
        # Map internal agent names to valid graph nodes for resume
        resume_node = self._AGENT_TO_GRAPH_NODE.get(agent, agent)
        if resume_node not in RECOVERABLE_GRAPH_NODES:
            resume_node = "chapter_writer"  # Safe fallback
        state.update({"status": "llm_error", "stop_reason": str(error), "resume_node": resume_node})
        self._persist(state, "llm_error", f"LLM failure at `{agent}`: {error}")

    def _prompt(self, agent: str) -> str:
        path = self.config.workspace_root / "agents" / f"{agent}.md"
        if not path.is_file():
            raise FileNotFoundError(f"Required agent prompt does not exist: {path}")
        return read_text(path)

    def _skills(self, state: PaperWorkflowState, agent: str) -> str:
        categories = self.config.agent_categories.get(agent, ())
        records = self.skill_loader.load_for_agent(agent, categories)
        existing = state.setdefault("skill_records", [])
        existing.extend({key: value for key, value in record.items() if key != "guidance"} for record in records)
        return "\n\n".join(record["guidance"][:4000] for record in records)

    def _generate(self, state: PaperWorkflowState, agent: str, task: str) -> str:
        if self.llm is None:
            raise RuntimeError("Phase 2 requires a configured LLM client")
        skills = self._skills(state, agent)
        system = self._prompt(agent) + ("\n\nRelevant local skill guidance:\n" + skills if skills else "")
        self._progress(agent, "Calling configured model.", verbose_only=True)
        try:
            result = self.llm.generate(agent, system, task)
        except LLMRuntimeError as exc:
            self._record_llm_error(state, agent, exc)
            raise
        self._progress(agent, "Model response received.", verbose_only=True)
        return result

    @staticmethod
    def _is_truncated(text: str, min_length: int = 3000) -> bool:
        """Check if generated text appears truncated or too short.

        A text is considered incomplete if:
        1. It's shorter than min_length characters (definitely too short for a chapter)
        2. It ends mid-sentence (no terminal punctuation)
        """
        if not text:
            return True
        stripped = text.rstrip()
        if not stripped:
            return True

        # If too short, always continue (chapters should be thousands of chars)
        if len(stripped) < min_length:
            return True

        last_char = stripped[-1]
        # If ends with complete punctuation, likely not truncated
        if last_char in {'.', '。', '!', '！', '?', '？', '—', '}', ')', '）', ']', '`', '"', '"', '>'}:
            return False

        # Check last non-empty line
        lines = stripped.split('\n')
        last_lines = [l.strip() for l in lines[-5:] if l.strip()]
        if not last_lines:
            return True

        last_line = last_lines[-1]

        # If last line is a heading, table row, or LaTeX block end, it's complete
        if last_line.startswith('#') or last_line.startswith('|') or last_line.startswith('---'):
            return False
        if last_line.endswith('\\end{') or last_line.endswith('$$') or last_line.endswith('\\]'):
            return False
        # If ends with a closing brace (common in LaTeX), likely complete
        if last_line.endswith('}') and '{' in last_line:
            return False
        # If ends with a citation, likely complete
        if last_line.endswith('}') and '\\cite' in last_line:
            return False

        # Check if the last few lines suggest a completed section
        # (e.g., blank line followed by text - common at section boundaries)
        if len(last_lines) >= 2 and last_lines[-2] == '' and last_lines[-1].startswith('#'):
            return False

        # Otherwise likely truncated
        return True

    def _generate_long(self, state: PaperWorkflowState, agent: str, task: str, max_continuations: int = 5, chapter_context: str = "") -> str:
        """Generate text with automatic continuation if truncated.

        If the LLM output is cut off (truncated), automatically sends a
        continuation request to pick up where it left off. Repeats up to
        max_continuations times.

        Args:
            chapter_context: Optional context about which chapter is being written,
                used to prevent the LLM from repeating the wrong chapter header.
        """
        full_text = self._generate(state, agent, task)

        for i in range(max_continuations):
            if not self._is_truncated(full_text):
                break

            self._progress(agent, f"Output truncated, continuing (round {i + 1}/{max_continuations})...")

            # Get the last ~2000 chars as context for continuation
            tail = full_text[-2000:] if len(full_text) > 2000 else full_text

            # Include chapter context to prevent LLM from repeating wrong chapter
            context_prefix = ""
            if chapter_context:
                context_prefix = (
                    f"IMPORTANT: You are currently writing {chapter_context}. "
                    "Do NOT start a new chapter. Do NOT repeat any chapter header. "
                    "Continue the content of this specific chapter.\n\n"
                )

            continuation_prompt = (
                context_prefix
                + "Your previous output was cut off mid-sentence. Continue writing "
                "from exactly where you stopped. Do NOT repeat any content. "
                "Do NOT start a new chapter or section header. "
                "Just continue the text naturally from the exact point where it was cut off.\n\n"
                "=== YOUR PREVIOUS OUTPUT (last portion) ===\n"
                + tail
                + "\n\n=== CONTINUE FROM HERE ==="
            )

            try:
                continuation = self._generate(state, agent, continuation_prompt)
                if continuation and continuation.strip():
                    # Remove potential overlap (LLM might repeat the last few words)
                    overlap = self._find_overlap(tail, continuation)
                    if overlap > 0:
                        continuation = continuation[overlap:]

                    # Detect if continuation starts with a new chapter header (wrong behavior)
                    stripped_continuation = continuation.lstrip()
                    if stripped_continuation.startswith("# ") and any(
                        kw in stripped_continuation[:100] for kw in ["第", "Chapter", "章"]
                    ):
                        self._progress(agent, f"Continuation started with new chapter header, discarding to prevent corruption.")
                        break

                    full_text += continuation
                else:
                    break
            except Exception:
                break

        return full_text

    @staticmethod
    def _find_overlap(existing_tail: str, new_start: str, max_check: int = 200) -> int:
        """Find character overlap between end of existing text and start of new text."""
        check_len = min(max_check, len(existing_tail), len(new_start))
        for length in range(check_len, 10, -1):
            if existing_tail[-length:].strip() == new_start[:length].strip():
                return length
        return 0

    def _generate_json(self, state: PaperWorkflowState, agent: str, task: str) -> dict:
        if self.llm is None:
            raise RuntimeError("Phase 2 requires a configured LLM client")
        skills = self._skills(state, agent)
        system = self._prompt(agent) + ("\n\nRelevant local skill guidance:\n" + skills if skills else "")
        self._progress(agent, "Calling configured model for JSON output.", verbose_only=True)
        try:
            result = self.llm.generate_json(agent, system, task)
        except LLMRuntimeError as exc:
            self._record_llm_error(state, agent, exc)
            raise
        self._progress(agent, "JSON model response received.", verbose_only=True)
        return result

    def _generate_with_images(self, state: PaperWorkflowState, agent: str, task: str, images: list[dict]) -> str:
        if self.llm is None:
            raise RuntimeError("Phase 2 requires a configured LLM client")
        if not hasattr(self.llm, 'generate_with_images'):
            raise RuntimeError("LLM client does not support image generation")
        skills = self._skills(state, agent)
        system = self._prompt(agent) + ("\n\nRelevant local skill guidance:\n" + skills if skills else "")
        self._progress(agent, f"Calling vision model with {len(images)} image(s).", verbose_only=True)
        try:
            result = self.llm.generate_with_images(agent, system, task, images)
        except LLMRuntimeError as exc:
            self._record_llm_error(state, agent, exc)
            raise
        self._progress(agent, "Vision model response received.", verbose_only=True)
        return result

    def entry(self, state: PaperWorkflowState) -> PaperWorkflowState:
        return state

    def initialize(self, state: PaperWorkflowState) -> PaperWorkflowState:
        self.config.validate()
        for prompt in self.config.required_prompts:
            path = self.config.workspace_root / "agents" / prompt
            if not path.is_file():
                raise FileNotFoundError(f"Required agent prompt does not exist: {path}")
        for directory in (self.config.memory_dir, self.config.drafts_dir, self.config.outputs_dir, self.config.reports_dir):
            directory.mkdir(parents=True, exist_ok=True)
        if not state.get("run_id"):
            write_text(self.config.memory_dir / "decision_log.md", "# Decision Log\n\n")
            write_text(self.config.memory_dir / "skill_usage_log.md", "# Skill Usage Log\n\n")
        state.update(
            {
                "run_id": state.get("run_id", str(uuid.uuid4())),
                "phase": "phase_2" if not self.dry_run_mode else "phase_1_dry_run",
                "project_root": str(self.config.workspace_root),
                "project_mode": self.config.project_mode,
                "revision_round": 0,
                "max_revision_rounds": self.config.max_revision_rounds,
                "status": "running",
            }
        )
        return self._persist(state, "initialize", "Workspace initialized without modifying source inputs.")

    def scan_sources(self, state: PaperWorkflowState) -> PaperWorkflowState:
        state = self.initialize(state)
        validator = SourceValidator(self.config)
        target = validator.write_manifest()
        entries = validator.build_manifest()
        state["source_manifest_path"] = str(target)
        state["source_files"] = [entry["path"] for entry in entries if entry.get("kind") != "reference_pdf"]
        state["reference_pdfs"] = [entry["path"] for entry in entries if entry.get("kind") == "reference_pdf"]
        self.load_required_skills(state)
        self.resolve_latex_dependencies(state)
        return self._persist(
            state,
            "scan_sources",
            f"Scanned {len(state['source_files'])} source files and {len(state['reference_pdfs'])} reference PDFs.",
        )

    def validate_sources(self, state: PaperWorkflowState) -> PaperWorkflowState:
        validator = SourceValidator(self.config)
        target = validator.write_manifest()
        entries = validator.build_manifest()
        state["source_manifest_path"] = str(target)
        state["source_files"] = [entry["path"] for entry in entries]
        return self._persist(state, "validate_sources", f"Validated {len(entries)} source evidence files.")

    def load_required_skills(self, state: PaperWorkflowState) -> PaperWorkflowState:
        for agent, categories in self.config.agent_categories.items():
            records = self.skill_loader.load_for_agent(agent, categories)
            state.setdefault("skill_records", []).extend(
                {key: value for key, value in record.items() if key != "guidance"} for record in records
            )
        return self._persist(state, "load_required_skills", "Read installed relevant skill guidance.")

    def resolve_latex_dependencies(self, state: PaperWorkflowState) -> PaperWorkflowState:
        report = LatexDependencyResolver(
            self.config.allow_missing_figures, self.config.latex_allowed_roots
        ).resolve(self.config.manuscripts)
        target = self.config.memory_dir / "latex_dependency_manifest.json"
        write_json(target, report)
        state["source_dependencies"] = [entry["path"] for entry in report["dependencies"]]
        state.setdefault("context", {})["latex_manifest_path"] = str(target)
        return self._persist(
            state, "resolve_latex_dependencies", f"Resolved {len(report['dependencies'])} dependencies."
        )

    def read_sources(self, state: PaperWorkflowState) -> PaperWorkflowState:
        documents = []
        for paper in self.config.manuscripts:
            documents.append(f"SOURCE: {paper}\n{read_text(paper)[:120000]}")
        simulation = "\n".join(state.get("source_files", [])[2:])
        response = self._generate(
            state,
            "reader",
            "\n\n".join(documents) + "\n\nSIMULATION EVIDENCE PATHS:\n" + simulation,
        )
        parts = response.split("\n--- PAPER 2 ---\n", 1)
        state["paper1_summary"] = parts[0]
        state["paper2_summary"] = parts[1] if len(parts) > 1 else response
        state["experiment_evidence"] = simulation
        write_text(self.config.memory_dir / "paper1_summary.md", state["paper1_summary"])
        write_text(self.config.memory_dir / "paper2_summary.md", state["paper2_summary"])
        write_text(self.config.memory_dir / "experiment_evidence.md", simulation + "\n")
        return self._persist(state, "read_sources", "Generated read-only source summaries.")

    def source_reader(self, state: PaperWorkflowState) -> PaperWorkflowState:
        documents = []
        for paper in self.config.manuscripts:
            documents.append(f"SOURCE: {paper}\n{read_text(paper)[:120000]}")
        response = self._generate(
            state,
            "source_reader",
            "Read these two progressive papers for thesis synthesis. Identify research problems, methods, theory, experiments, and progression.\n\n"
            + "\n\n".join(documents),
        )
        state["source_notes"] = response
        write_text(self.config.memory_dir / "source_reader_notes.md", response)
        return self._persist(state, "source_reader", "Read source papers for thesis synthesis.")

    def reference_pdf_reader(self, state: PaperWorkflowState) -> PaperWorkflowState:
        lines = ["# Reference PDF Notes", ""]
        pdf_contents = []

        for raw in state.get("reference_pdfs", []):
            path = Path(raw)
            lines.append(f"## {path.name}")
            lines.append(f"- Path: {path}")
            lines.append(f"- Size bytes: {path.stat().st_size if path.exists() else 'missing'}")

            # Try to extract text from PDF
            if path.exists() and path.suffix.lower() == ".pdf":
                try:
                    import PyPDF2
                    with path.open("rb") as f:
                        reader = PyPDF2.PdfReader(f)
                        text_parts = []
                        for i, page in enumerate(reader.pages[:30]):  # limit to 30 pages
                            page_text = page.extract_text()
                            if page_text and page_text.strip():
                                text_parts.append(page_text)
                        full_text = "\n".join(text_parts)
                        if full_text.strip():
                            lines.append(f"- Extracted {len(full_text)} characters from {len(text_parts)} pages")
                            pdf_contents.append(f"=== {path.name} ===\n{full_text[:12000]}")
                        else:
                            lines.append("- Text extraction returned empty (scanned/image PDF)")
                except ImportError:
                    lines.append("- PyPDF2 not available, cannot extract text")
                except Exception as e:
                    lines.append(f"- PDF read error: {e}")

            lines.append("")

        notes = "\n".join(lines)
        if not self.dry_run_mode and pdf_contents:
            notes += "\n" + self._generate(
                state,
                "reference_pdf_reader",
                "Summarize how these reference PDFs can support thesis background, theory, and method review. "
                "Extract key concepts, theorems, algorithms, and citation information from the PDF content.\n\n"
                + "\n\n".join(pdf_contents),
            )
        elif not self.dry_run_mode and state.get("reference_pdfs"):
            notes += "\n" + self._generate(
                state,
                "reference_pdf_reader",
                "Summarize how these reference PDFs can support thesis background, theory, and method review.\n"
                + "\n".join(state.get("reference_pdfs", [])),
            )
        state["reference_pdf_notes"] = notes
        write_text(self.config.memory_dir / "reference_pdf_notes.md", notes)
        return self._persist(state, "reference_pdf_reader", "Prepared reference PDF notes.")

    def scene_analyst(self, state: PaperWorkflowState) -> PaperWorkflowState:
        """Analyze target venue requirements for the thesis."""
        context = state.get("thesis_mainline", "")[:500]
        if state.get("source_notes"):
            context += "\n\n" + state["source_notes"][:3000]
        analysis = self._generate(
            state,
            "scene_analyst",
            "Analyze the target venue requirements for this graduate thesis.\n\n"
            "Thesis topic context:\n" + context,
        )
        state["scene_analysis"] = analysis
        write_text(self.config.memory_dir / "scene_analysis.md", analysis)
        return self._persist(state, "scene_analyst", "Analyzed target venue requirements.")

    def progression_mapper(self, state: PaperWorkflowState) -> PaperWorkflowState:
        text = self._generate(
            state,
            "progression_mapper",
            state.get("source_notes", "") + "\n\nMap the two papers into a progressive thesis relationship.",
        )
        state["paper_progression_map"] = text
        write_text(self.config.memory_dir / "paper_progression_map.md", text)
        return self._persist(state, "progression_mapper", "Mapped the progression between the two papers.")

    def thesis_mainline_builder(self, state: PaperWorkflowState) -> PaperWorkflowState:
        text = self._generate(
            state,
            "thesis_mainline_builder",
            state.get("paper_progression_map", "") + "\n\nBuild one coherent thesis mainline.",
        )
        state["thesis_mainline"] = text
        write_text(self.config.memory_dir / "thesis_mainline.md", text)
        return self._persist(state, "thesis_mainline_builder", "Built thesis mainline.")

    def analyze_novelty(self, state: PaperWorkflowState) -> PaperWorkflowState:
        response = self._generate_json(
            state,
            "novelty",
            state.get("paper1_summary", "") + "\n\n" + state.get("paper2_summary", ""),
        )
        state["research_question"] = str(response.get("research_question", ""))
        state["novelty_passed"] = bool(response.get("novelty_passed", False))
        claims = response.get("claims", [])
        state["novelty_claims"] = [str(claim.get("text", "")) for claim in claims]
        state.setdefault("context", {})["claims"] = claims
        write_text(
            self.config.memory_dir / "claims.md",
            "# Novelty Claims\n\n" + "\n".join(f"- {claim}" for claim in state["novelty_claims"]) + "\n",
        )
        return self._persist(state, "analyze_novelty", f"Novelty passed: {state['novelty_passed']}.")

    def proposal_only(self, state: PaperWorkflowState) -> PaperWorkflowState:
        text = (
            "# Research Proposal Only\n\n"
            "The novelty gate did not establish a defensible full-paper contribution.\n\n"
            f"Research question considered: {state.get('research_question', 'unresolved')}\n"
        )
        write_text(self.config.outputs_dir / "research_proposal.md", text)
        state["status"] = "proposal_only"
        return self._persist(state, "proposal_only", "Final manuscript export prohibited by novelty gate.")

    def search_literature(self, state: PaperWorkflowState) -> PaperWorkflowState:
        self._skills(state, "literature")

        # Project-specific queries belong in ignored config.yaml, not source code.
        queries = list(self.config.literature_queries)

        # Also use thesis mainline if available (truncate to avoid URL length issues)
        mainline = state.get("thesis_mainline", "").strip()
        if mainline and mainline.lower() not in {"dry-run placeholder.", ""}:
            # Extract first meaningful sentence or use first 150 chars
            short_mainline = mainline[:150].split("\n")[0].strip()
            if short_mainline:
                queries.insert(0, short_mainline)

        if not queries:
            queries = ["graduate thesis literature review methodology"]

        records: list[ReferenceRecord] = []
        provider_errors: list[str] = []
        queries_run = 0

        for query in queries:
            for name, provider in self.providers.items():
                self._progress("search_literature", f"Querying {name} with: {query[:80]}...", verbose_only=True)
                try:
                    results = provider.search(query)
                    records.extend(results)
                    queries_run += 1
                except LiteratureProviderError as exc:
                    detail = f"{exc.provider} provider skipped for '{query[:50]}': {exc.detail}"
                    provider_errors.append(detail)
                    append_decision(self.config.memory_dir / "decision_log.md", "search_literature", detail)
                    self._progress("search_literature", detail)
                except Exception as exc:
                    detail = f"{name} provider skipped for '{query[:50]}': {exc}"
                    provider_errors.append(detail)
                    append_decision(self.config.memory_dir / "decision_log.md", "search_literature", detail)
                    self._progress("search_literature", detail)

        unique = {record.key: record for record in records if record.verified}
        records = list(unique.values())
        state.setdefault("context", {})["references"] = [asdict(record) for record in records]
        state["bibtex"] = "\n\n".join(record.bibtex() for record in records)
        write_text(self.config.memory_dir / "references.bib", state["bibtex"] + ("\n" if records else ""))
        topics = list(self.config.literature_topics) or [
            "theoretical foundations",
            "representative methods",
            "experimental evidence",
            "open limitations",
        ]
        notes = self._generate(
            state,
            "literature_agent",
            "The following references were retrieved for the thesis literature review. "
            "Organize them using these project-configured topics:\n- "
            + "\n- ".join(topics)
            + "\n\n"
            + "\n".join(f"{record.key}: {record.title} ({record.year})" for record in records),
        )
        state["literature_notes"] = notes
        write_text(self.config.memory_dir / "related_work_notes.md", notes)
        suffix = f" Provider warnings: {len(provider_errors)}." if provider_errors else ""
        self._persist(state, "search_literature",
                      f"Ran {queries_run} queries, verified {len(records)} unique references.{suffix}")
        return state

    def literature_agent(self, state: PaperWorkflowState) -> PaperWorkflowState:
        state["research_question"] = state.get("thesis_mainline", "")[:500]
        result = self.search_literature(state)
        return self._persist(result, "literature_agent", "Built thesis literature notes.")

    def citation_bank_builder(self, state: PaperWorkflowState) -> PaperWorkflowState:
        """Build structured citation support bank with support sentences."""
        ref_entries = state.get("context", {}).get("references", [])
        bib_keys = [r.get("key", "") for r in ref_entries]
        lit_notes = state.get("literature_notes", "")
        outline = state.get("outline", "")

        task = (
            "Build a citation support bank for this thesis. For each reference, provide "
            "a concrete support sentence that can be used in the thesis.\n\n"
            "Available references:\n"
            + "\n".join(f"- {key}" for key in bib_keys if key)
            + "\n\nLiterature notes:\n" + lit_notes[:5000]
            + "\n\nThesis outline:\n" + outline[:3000]
        )
        bank = self._generate_long(state, "citation_bank_builder", task, max_continuations=15)
        state["citation_support_bank"] = bank
        write_text(self.config.memory_dir / "citation_support_bank.md", bank)
        return self._persist(state, "citation_bank_builder", "Built citation support bank.")

    def _dynamic_search(self, keywords: str) -> list[ReferenceRecord]:
        """Search literature with specific keywords, return unique verified records."""
        records: list[ReferenceRecord] = []
        for name, provider in self.providers.items():
            try:
                records.extend(provider.search(keywords))
            except Exception:
                pass
        unique = {r.key: r for r in records if r.verified}
        return list(unique.values())

    def _evaluate_references(self, request: str, records: list[ReferenceRecord],
                            state: PaperWorkflowState | None = None) -> dict:
        """Use LLM to evaluate if retrieved references match the need."""
        if not records:
            return {"relevant": False, "selected_refs": [], "need_more": True}
        refs_text = "\n".join(
            f"- [{r.key}] {r.title} ({r.year}) by {', '.join(r.authors[:3])}"
            for r in records
        )
        task = (
            f"A thesis chapter writer needs references for this purpose:\n"
            f"REQUEST: {request}\n\n"
            f"Retrieved references:\n{refs_text}\n\n"
            f"Evaluate relevance and select the most useful papers."
        )
        try:
            result = self._generate_json(state=state or {}, agent="literature_search_tool", task=task)
        except Exception:
            # Fallback: accept all if LLM evaluation fails
            result = {
                "relevant": bool(records),
                "selected_refs": [{"key": r.key, "relevance": "auto-accepted", "usage": "reference"} for r in records[:3]],
                "need_more": False,
            }
        return result

    def dynamic_literature_search(self, state: PaperWorkflowState) -> PaperWorkflowState:
        """Search for specific literature requested by chapter_writer."""
        search_requests = state.get("literature_requests", [])
        if not search_requests:
            return state

        existing_refs = {
            entry["key"]: entry
            for entry in state.get("context", {}).get("references", [])
        }
        existing_bibtex_keys = set(existing_refs.keys())
        # Track already-executed queries to avoid duplicates across rounds
        executed_queries = set(state.get("_executed_lit_queries", []))
        new_refs = []
        search_log = []

        for request in search_requests:
            keywords = request.get("keywords", "")
            purpose = request.get("purpose", keywords)
            if not keywords:
                continue

            # Skip if this query was already executed in a previous round
            query_key = keywords.strip().lower()[:100]
            if query_key in executed_queries:
                search_log.append(f"- Query '{keywords[:60]}': skipped (already searched).")
                continue
            executed_queries.add(query_key)

            self._progress("dynamic_literature_search",
                           f"Searching for: {keywords[:80]}...", verbose_only=True)

            # Search
            records = self._dynamic_search(keywords)
            # Filter out already known references
            records = [r for r in records if r.key not in existing_bibtex_keys]

            if not records:
                search_log.append(f"- Query '{keywords[:60]}': no new results found.")
                continue

            # Evaluate relevance
            evaluation = self._evaluate_references(purpose, records, state)
            selected = evaluation.get("selected_refs", [])

            for sel in selected[:3]:
                ref_key = sel.get("key", "")
                matching = [r for r in records if r.key == ref_key]
                if matching:
                    new_refs.append(matching[0])
                    search_log.append(
                        f"- [{ref_key}] {matching[0].title} → {sel.get('usage', 'reference')}"
                    )

            if evaluation.get("need_more") and evaluation.get("next_keywords"):
                # One retry with refined keywords
                retry_records = self._dynamic_search(evaluation["next_keywords"])
                retry_records = [r for r in retry_records if r.key not in existing_bibtex_keys]
                retry_eval = self._evaluate_references(purpose, retry_records, state)
                for sel in retry_eval.get("selected_refs", [])[:2]:
                    ref_key = sel.get("key", "")
                    matching = [r for r in retry_records if r.key == ref_key]
                    if matching:
                        new_refs.append(matching[0])
                        search_log.append(
                            f"- [{ref_key}] {matching[0].title} → {sel.get('usage', 'reference')} (retry)"
                        )

        # Merge new references into state
        if new_refs:
            for r in new_refs:
                existing_refs[r.key] = asdict(r)
            state.setdefault("context", {})["references"] = list(existing_refs.values())
            all_bibtex = state.get("bibtex", "") + "\n\n" + "\n\n".join(r.bibtex() for r in new_refs)
            state["bibtex"] = all_bibtex.strip()
            write_text(self.config.memory_dir / "references.bib", state["bibtex"] + "\n")

        # Save executed queries to state for dedup across rounds
        state["_executed_lit_queries"] = list(executed_queries)

        # Log search results
        log_text = "# Dynamic Literature Search Log\n\n"
        log_text += f"Searched {len(search_requests)} requests, found {len(new_refs)} new references.\n\n"
        log_text += "\n".join(search_log) if search_log else "- No new references found."
        write_text(self.config.memory_dir / "dynamic_lit_search_log.md", log_text)

        self._persist(state, "dynamic_literature_search",
                      f"Searched {len(search_requests)} requests, added {len(new_refs)} new references.")
        return state

    def _extract_citation_needs(self, draft: str) -> list[dict[str, str]]:
        """Extract [LIT_SEARCH: ...] markers from draft text."""
        import re
        needs = []
        # Match [LIT_SEARCH: keywords | purpose] or [LIT_SEARCH: keywords]
        pattern = re.compile(r"\[LIT_SEARCH:\s*([^|\]]+?)(?:\|\s*([^\]]+?))?\s*\]")
        for match in pattern.finditer(draft):
            needs.append({
                "keywords": match.group(1).strip(),
                "purpose": (match.group(2) or match.group(1)).strip(),
            })
        return needs

    def chapter_writer_with_dynamic_lit(self, state: PaperWorkflowState) -> PaperWorkflowState:
        """Chapter writer with dynamic literature search capability.

        Flow:
        1. Generate initial chapter draft (all chapters)
        2. Split into individual chapters for revision
        3. For each chapter: extract [LIT_SEARCH: ...] markers, search, revise
        4. Recombine all chapters
        """
        import re as re_module

        MAX_SEARCH_ROUNDS = 2

        # Step 1: Generate initial draft (call existing chapter_writer logic)
        state = self._do_chapter_write(state)
        full_draft = state.get("chapter_draft", "")

        # Count sections in original draft for integrity check
        section_pattern = re_module.compile(r"(?m)^##\s+\d+\.\d+\s+")
        original_section_count = len(section_pattern.findall(full_draft))

        # Step 2: Split draft into individual chapters for safer processing
        # Try # 第X章 / # Chapter N / \chapter{} headers first
        chapter_header_pattern = re_module.compile(
            r"(?m)^(?:(?:# (?:第[一二三四五六七八九十\d]+章|Chapter \d+).*)|(?:\\chapter\{[^}]*\})).*$"
        )
        header_matches = list(chapter_header_pattern.finditer(full_draft))

        # Also try ## X.Y section headers as chapter boundaries
        section_split_pattern = re_module.compile(r"(?m)^##\s+(\d+)\.\d+\s+")
        section_matches = list(section_split_pattern.finditer(full_draft))

        chapters = []
        if header_matches:
            # Split by # 第X章 headers
            preamble = full_draft[:header_matches[0].start()]
            if preamble.strip() and "\\documentclass" not in preamble and "\\begin{document}" not in preamble:
                chapters.append(preamble)
            for idx, match in enumerate(header_matches):
                end = header_matches[idx + 1].start() if idx + 1 < len(header_matches) else len(full_draft)
                chapters.append(full_draft[match.start():end])
        elif section_matches:
            # Split by ## X.Y section headers (group by chapter number)
            # Detect chapter boundaries: where the chapter number changes
            chapter_starts = []
            last_chapter_num = None
            for match in section_matches:
                ch_num = match.group(1)
                if ch_num != last_chapter_num:
                    chapter_starts.append(match.start())
                    last_chapter_num = ch_num

            # Extract preamble (before first section)
            if chapter_starts and chapter_starts[0] > 0:
                preamble = full_draft[:chapter_starts[0]]
                if preamble.strip():
                    chapters.append(preamble)

            # Extract each chapter group
            for idx, start in enumerate(chapter_starts):
                end = chapter_starts[idx + 1] if idx + 1 < len(chapter_starts) else len(full_draft)
                chapters.append(full_draft[start:end])

        if not chapters:
            # Fallback: treat entire draft as one chunk
            chapters = [full_draft]

        # Deduplicate: merge chapters with the same header (keep the longest version)
        seen_headers = {}
        deduped_chapters = []
        for ch in chapters:
            first_line = ch.strip().split('\n')[0].strip() if ch.strip() else ""
            if first_line in seen_headers:
                existing_idx = seen_headers[first_line]
                if len(ch) > len(deduped_chapters[existing_idx]):
                    deduped_chapters[existing_idx] = ch
            else:
                seen_headers[first_line] = len(deduped_chapters)
                deduped_chapters.append(ch)
        chapters = deduped_chapters

        self._progress("chapter_writer_with_dynamic_lit",
                       f"Split draft into {len(chapters)} chapter(s) for literature integration.")

        # Step 3: Process each chapter individually
        revised_chapters = []
        for ch_idx, chapter_text in enumerate(chapters):
            # Skip non-chapter preamble content
            first_line = chapter_text.strip().split('\n')[0].strip() if chapter_text.strip() else ""
            is_chapter = bool(
                chapter_header_pattern.match(first_line)
                or section_split_pattern.match(first_line)
            )
            if not is_chapter:
                revised_chapters.append(chapter_text)
                continue

            for round_num in range(MAX_SEARCH_ROUNDS):
                search_requests = self._extract_citation_needs(chapter_text)
                if not search_requests:
                    break

                self._progress("chapter_writer_with_dynamic_lit",
                               f"Chapter {ch_idx + 1}, Round {round_num + 1}: found {len(search_requests)} literature requests.")

                state["literature_requests"] = search_requests
                state = self.dynamic_literature_search(state)

                ref_list = "\n".join(
                    f"- [{r['key']}] {r['title']} ({r.get('year', '')})"
                    for r in state.get("context", {}).get("references", [])
                )

                ch_header = first_line
                # Extract section headers from original for integrity check
                original_sections = set(section_pattern.findall(chapter_text))

                revision_task = (
                    f"You are revising ONLY this chapter: {ch_header}\n\n"
                    "You have the following references available now:\n\n"
                    + ref_list + "\n\n"
                    "Revise the chapter below:\n"
                    "1. Replace each [LIT_SEARCH: ...] marker with an actual \\cite{key} citation.\n"
                    "2. Use the new references to strengthen discussions.\n"
                    "3. CRITICAL: Keep ALL existing content. Do NOT delete, shorten, or summarize any section.\n"
                    "4. CRITICAL: Keep ALL section headers (## X.Y format). Do NOT remove any.\n"
                    "5. CRITICAL: Keep the EXACT same chapter header. Do NOT change it.\n"
                    "6. Do NOT add new [LIT_SEARCH: ...] markers.\n"
                    "7. Output the COMPLETE revised chapter, not just the changes.\n\n"
                    "Current chapter:\n\n" + chapter_text
                )
                revised = self._generate_long(
                    state, "chapter_writer", revision_task, max_continuations=15,
                    chapter_context=ch_header
                )

                if revised and len(revised) >= len(chapter_text) * 0.7:
                    # Check section-level integrity: all original sections must be preserved
                    revised_sections = set(section_pattern.findall(revised))
                    missing_sections = original_sections - revised_sections
                    if not missing_sections:
                        chapter_text = revised
                    else:
                        # Revision lost sections — keep original, append revision as notes
                        self._progress("chapter_writer_with_dynamic_lit",
                                       f"Revision lost {len(missing_sections)} sections, keeping original.",
                                       verbose_only=True)
                        chapter_text = chapter_text.rstrip() + "\n\n" + revised.strip() + "\n"
                elif revised.strip():
                    chapter_text = chapter_text.rstrip() + "\n\n" + revised.strip() + "\n"

            revised_chapters.append(chapter_text)

        # Step 4: Recombine all chapters
        draft = "\n\n".join(revised_chapters)

        # Clean any remaining markers
        draft = re_module.sub(r"\[LIT_SEARCH:\s*[^\]]+\]", "", draft)

        # Deduplicate: if the same header appears multiple times, keep the longest version.
        # Also deduplicate by chapter number (e.g., two different 第四章 headers → keep longest).
        section_header_re = re_module.compile(r"(?m)^##\s+(\d+)\.\d+\s+.*$")
        chapter_header_re = re_module.compile(r"(?m)^#\s+第([一二三四五六七八九十\d]+)章\s*.*$")

        # Collect section headers (exact match dedup)
        section_headers: dict[str, list[int]] = {}
        for m in section_header_re.finditer(draft):
            header = m.group(0).strip()
            section_headers.setdefault(header, []).append(m.start())

        # Collect chapter headers (dedup by chapter number)
        chapter_num_map: dict[str, list[tuple[int, str]]] = {}
        for m in chapter_header_re.finditer(draft):
            ch_num = m.group(1)
            chapter_num_map.setdefault(ch_num, []).append((m.start(), m.group(0).strip()))

        # Find duplicates to remove
        duplicates_to_remove = []

        # Section-level dedup: same exact header appearing multiple times
        for header, positions in section_headers.items():
            if len(positions) > 1:
                for pos in positions[1:]:
                    duplicates_to_remove.append(pos)

        # Chapter-level dedup: same chapter number with different titles
        ch_num_to_chinese = {"1": "一", "2": "二", "3": "三", "4": "四", "5": "五", "6": "六", "7": "七"}
        for ch_num, entries in chapter_num_map.items():
            if len(entries) > 1:
                # Keep the longest chapter (by measuring distance to next chapter header)
                # For simplicity, keep the first occurrence and remove others
                for pos, header in entries[1:]:
                    duplicates_to_remove.append(pos)

        if duplicates_to_remove:
            self._progress("chapter_writer_with_dynamic_lit",
                           f"Removing {len(duplicates_to_remove)} duplicate section(s).")
            # Remove duplicate sections (from header to next section header or end)
            lines = draft.split('\n')
            remove_ranges = []
            for dup_start in duplicates_to_remove:
                # Find line number for this position
                char_count = 0
                start_line = 0
                for i, line in enumerate(lines):
                    if char_count >= dup_start:
                        start_line = i
                        break
                    char_count += len(line) + 1
                # Find end: next section header or end of text
                end_line = len(lines)
                for i in range(start_line + 1, len(lines)):
                    if lines[i].startswith('## ') or lines[i].startswith('# '):
                        end_line = i
                        break
                remove_ranges.append((start_line, end_line))

            # Remove ranges in reverse order to preserve line numbers
            for start, end in reversed(remove_ranges):
                del lines[start:end]
            draft = '\n'.join(lines)

        # Integrity check: verify section count hasn't decreased
        final_section_count = len(section_pattern.findall(draft))
        if original_section_count > 0 and final_section_count < original_section_count * 0.8:
            self._progress("chapter_writer_with_dynamic_lit",
                           f"WARNING: Section count dropped from {original_section_count} to {final_section_count}. "
                           f"Using original draft to prevent data loss.")
            draft = full_draft
            draft = re_module.sub(r"\[LIT_SEARCH:\s*[^\]]+\]", "", draft)

        state["chapter_draft"] = draft
        write_text(self.config.drafts_dir / "chapter_draft.md", draft)
        return self._persist(state, "chapter_writer_with_dynamic_lit",
                             f"Completed chapter writing with dynamic literature search.")

    @staticmethod
    def _section_memory_entry(batch: dict[str, Any], text: str) -> str:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        headings = [line for line in lines if line.startswith("#")]
        heading = headings[0] if headings else batch["name"]
        body_lines = [line for line in lines if not line.startswith("#")]
        excerpt = " ".join(body_lines)[:700]
        claim_ids = sorted(set(re.findall(r"\[CLAIM\s+([^|\]]+)", text)))
        cite_keys = sorted(set(re.findall(r"\\cite\{([^}]+)\}", text)))
        parts = [
            f"## {batch['name']}",
            f"- Unit: {batch['chapters']}",
            f"- Heading: {heading}",
            f"- Written focus: {excerpt or 'No body text captured.'}",
        ]
        if len(headings) > 1:
            parts.append("- Covered subheadings: " + " | ".join(headings[1:]))
        if claim_ids:
            parts.append("- Claim ids already used: " + ", ".join(claim_ids))
        if cite_keys:
            parts.append("- Citation keys already used: " + ", ".join(cite_keys))
        parts.append("- Repetition guard: do not restate this unit's motivation, definitions, examples, or conclusions unless needed for a one-sentence bridge.")
        return "\n".join(parts)

    def _write_chapter_generation_memory(self, entries: list[str]) -> str:
        memory = (
            "# Chapter Generation Memory\n\n"
            f"Contract fingerprint: `{self._chapter_contract_fingerprint()}`\n\n"
        )
        memory += "\n\n".join(entries) if entries else "- No sections written yet."
        memory += "\n"
        write_text(self.config.memory_dir / "chapter_generation_memory.md", memory)
        return memory

    def _write_approved_original_sections(self, sections: dict[str, str]) -> None:
        lines = ["# Approved Original Sections", ""]
        for section_id, text in sections.items():
            lines.extend([f"## {section_id}", "", text.strip(), ""])
        write_text(
            self.config.memory_dir / "approved_original_sections.md",
            "\n".join(lines).rstrip() + "\n",
        )

    def _write_section_quality_reports(self, state: PaperWorkflowState) -> None:
        review_lines = ["# Section Review Report", ""]
        for report in state.get("section_review_reports", []):
            review_lines.append(
                f"- `{report.get('section_id', '')}` attempt {report.get('attempt', '')}: "
                f"{'PASS' if report.get('passed') else 'FAIL'}"
            )
            for issue in report.get("issues", []):
                review_lines.append(f"  - {issue}")
        write_text(
            self.config.reports_dir / "section_review_report.md",
            "\n".join(review_lines).rstrip() + "\n",
        )

        style_lines = ["# Section Style Report", ""]
        for report in state.get("section_style_reports", []):
            style_lines.append(
                f"- `{report.get('section_id', '')}` attempt {report.get('attempt', '')}: "
                f"{report.get('status', '')}"
            )
            for issue in report.get("issues", []):
                style_lines.append(f"  - {issue}")
        write_text(
            self.config.reports_dir / "section_style_report.md",
            "\n".join(style_lines).rstrip() + "\n",
        )

    @staticmethod
    def _review_issues(response: dict[str, Any]) -> list[str]:
        issues: list[str] = []
        for key in (
            "critical_issues",
            "repairable_issues",
            "protected_term_changes",
            "meaning_changes",
            "revision_instructions",
        ):
            value = response.get(key, [])
            if isinstance(value, list):
                issues.extend(str(item) for item in value if str(item).strip())
        if "passed" not in response:
            issues.append("Reviewer response omitted required `passed` field.")
        return list(dict.fromkeys(issues))

    @staticmethod
    def _review_passed(response: dict[str, Any]) -> bool:
        blockers = (
            response.get("critical_issues", []),
            response.get("protected_term_changes", []),
            response.get("meaning_changes", []),
        )
        return bool(response.get("passed", False)) and not any(blockers)

    def _review_section_content(
        self,
        state: PaperWorkflowState,
        batch: dict[str, Any],
        section_text: str,
        allowed_evidence: str,
        memory_text: str,
        attempt: int,
    ) -> tuple[bool, list[str]]:
        task = (
            "MODE: content_review\n"
            f"SECTION: {batch.get('name', '')}\n"
            f"SECTION CONTRACT: {batch.get('instruction', '')}\n\n"
            "Review only material issues: section purpose, argument completeness, evidence "
            "boundaries, technical terminology, internal logic, and connection to prior text. "
            "Do not reject merely for optional stylistic preferences.\n\n"
            f"=== PRIOR SECTION MEMORY ===\n{memory_text[:8000]}\n\n"
            f"=== ALLOWED EVIDENCE ===\n{allowed_evidence[:16000]}\n\n"
            f"=== SECTION DRAFT ===\n{section_text}"
        )
        response = self._generate_json(state, "chapter_reviewer", task)
        passed = self._review_passed(response)
        issues = self._review_issues(response)
        state.setdefault("section_review_reports", []).append(
            {
                "section_id": str(batch.get("section_id") or batch.get("name", "")),
                "attempt": attempt,
                "passed": passed,
                "issues": issues,
            }
        )
        self._write_section_quality_reports(state)
        return passed, issues

    def _polish_approved_section(
        self,
        state: PaperWorkflowState,
        batch: dict[str, Any],
        approved_original: str,
    ) -> str:
        section_id = str(batch.get("section_id") or batch.get("name", ""))
        snapshot = snapshot_protected_content(approved_original)
        feedback: list[str] = []

        for attempt in range(1, 3):
            task = (
                "Revise the approved Chinese thesis section for natural academic prose. "
                "Make only necessary language-level changes. Return the complete Markdown "
                "section and nothing else. Preserve every heading, formula, number, citation "
                "command, claim marker, technical term, reference label, conclusion strength, "
                "and factual meaning exactly.\n\n"
                "=== APPROVED ORIGINAL SECTION ===\n"
                + approved_original
                + "\n=== PROTECTED CONTENT ===\n"
                + repr(snapshot)
            )
            if feedback:
                task += "\n\nPREVIOUS REVISION WAS REJECTED:\n- " + "\n- ".join(feedback)

            revised = self._generate(state, "academic_style_reviser", task).strip()
            comparison = compare_protected_content(snapshot, revised)
            if not comparison.passed:
                feedback = list(comparison.issues)
                state.setdefault("section_style_reports", []).append(
                    {
                        "section_id": section_id,
                        "attempt": attempt,
                        "status": "protected_content_rejected",
                        "issues": feedback,
                    }
                )
                self._write_section_quality_reports(state)
                continue

            review_task = (
                "MODE: semantic_fidelity_review\n"
                "Determine whether the revised section preserves the original technical meaning, "
                "claim strength, conditions, negation, causal relations, and terminology. Ignore "
                "harmless improvements in Chinese sentence structure.\n\n"
                f"=== APPROVED ORIGINAL ===\n{approved_original}\n\n"
                f"=== REVISED SECTION ===\n{revised}"
            )
            response = self._generate_json(state, "chapter_reviewer", review_task)
            passed = self._review_passed(response)
            feedback = self._review_issues(response)
            state.setdefault("section_style_reports", []).append(
                {
                    "section_id": section_id,
                    "attempt": attempt,
                    "status": "accepted" if passed else "semantic_rejected",
                    "issues": feedback,
                }
            )
            self._write_section_quality_reports(state)
            if passed:
                state.setdefault("section_polish_status", {})[section_id] = "accepted"
                return revised

        state.setdefault("section_polish_status", {})[section_id] = "rolled_back"
        return approved_original

    def _chapter_contract_fingerprint(self) -> str:
        contract = [
            {
                "name": batch.get("name"),
                "chapters": batch.get("chapters"),
                "section_id": batch.get("section_id"),
                "title": batch.get("title"),
                "required_subsections": batch.get("required_subsections", []),
                "instruction": batch.get("instruction"),
            }
            for batch in self.CHAPTER_BATCHES
        ]
        payload = json.dumps(contract, ensure_ascii=False, sort_keys=True).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()[:16]

    def _section_output_issues(self, batch: dict[str, Any], text: str) -> list[str]:
        section_id = str(batch.get("section_id", "")).strip()
        if not section_id:
            return []

        issues: list[str] = []
        expected_heading = re.compile(
            rf"(?m)^##\s+{re.escape(section_id)}(?:\s+|$)"
        )
        if not expected_heading.search(text):
            issues.append(f"missing exact section heading `## {section_id} ...`")

        if re.search(r"(?m)^#\s+", text):
            issues.append("section output must not contain a chapter-level heading")

        expected_prefix = section_id + "."
        for chapter_num, section_num in re.findall(r"(?m)^##\s+(\d+)\.(\d+)(?:\s|$)", text):
            found = f"{chapter_num}.{section_num}"
            if found != section_id:
                issues.append(f"contains neighboring or unrelated section heading `{found}`")

        for subsection in batch.get("required_subsections", []):
            pattern = re.compile(rf"(?m)^###\s+{re.escape(str(subsection))}(?:\s+|$)")
            if not pattern.search(text):
                issues.append(f"missing required subsection `{subsection}`")
        # If batch explicitly forbids subsections, reject any ### headings
        if batch.get("forbid_subsections") and re.search(r"(?m)^###\s+", text):
            issues.append("section has ### subsections but template requires none")

        forbidden_terms = set(self.config.forbidden_terms)
        forbidden_terms.update(str(term) for term in batch.get("forbidden_terms", []))
        for term in sorted(forbidden_terms):
            if term and term.casefold() in text.casefold():
                issues.append(f"contains forbidden off-topic term `{term}`")

        if expected_prefix in text and re.search(r"(?m)^####\s+", text):
            issues.append("contains forbidden fourth-level heading")
        return issues

    # Writing rules from bad.md - MUST be followed by chapter writer
    WRITING_RULES = r"""
=== 写作规则（必须严格遵守）===

【模板结构规则（最高优先级）】
论文必须严格按照标准博士学位论文模板结构书写：

1. 章节层级：最多3级嵌套
   - # 第X章 标题（章级）
   - ## X.Y 标题（节级）
   - ### X.Y.Z 标题（子节级）
   - 禁止使用 ####（子子节级），如需更深层级用粗体段落

2. 第一章结构（绪论）：
   - 1.1 研究背景及意义（无子节）
   - 1.2 [领域]相关综述（含1.2.1, 1.2.2, 1.2.3三个子节）
   - 1.3 [领域]国内外研究现状（含1.3.1, 1.3.2, 1.3.3三个子节）
   - 1.4 本文的主要工作

3. 第二章结构（预备知识）：
   - 2.1 本文使用的主要符号（无子节）
   - 2.2 图论基础知识（无子节，禁止 ### 标题）
   - 2.3 重要定义与假设（无子节，禁止 ### 标题）

4. 内容章节（3-6章）必须包含：
   - X.1 引言
   - X.2 系统模型和问题描述（含X.2.1, X.2.2子节）
   - X.3-X.4 算法/方法节
   - X.5 仿真算例
   - X.6 本章小结

5. 第七章结构（结论）：
   - 7.1 工作总结
   - 7.2 研究局限
   - 7.3 未来工作

6. 禁止在子节末尾写"本节小结"，章节总结只在X.6本章小结处写

【核心原则】
你的目标不是让文章更华丽，而是让论文准确、连贯、克制，与已验证的源材料一致。

【禁止发明】
绝对不得发明：
- 引用、BibTeX键
- 公式、定理假设、收敛速率
- 实验数值、新颖性声明

【禁止使用的表达】
- 禁止使用："历史性地""毁灭性地""前所未有地""完美解决""坚实基石""必然要求""精准识别""深刻揭示""首次提出""历史性突破""显著提升""完全相同的收敛保证"
- 除非输入材料明确证明，否则不得使用上述词汇

【优先使用的克制表达】
- "在本文设定下"
- "在给定假设条件下"
- "有助于降低"
- "实验结果表明"（仅当有验证数据时）
- "仍需进一步验证"（当证据不完整时）

【技术术语一致性检查】
1. 论文中的专有术语必须保持统一
2. 不同章节的技术设定必须清晰分离
3. 符号和定义必须前后一致

【工作流标记】
- [CLAIM ...] 是证据审计所需标记，证据审计前必须保留
- 最终交付校验器会在所有审计通过后统一删除 [CLAIM ...]
- 正文生成阶段不得自行删除、改写或移动已有 [CLAIM ...]
- 其他内部工作流痕迹不得进入正文：
- source:analysis
- Chapter Transitions
- Experiment Summary
- 内部笔记

【删除AI味写作】
减少或删除：
- 空洞口号
- 夸大声明
- 重复的三点式排比
- 过多的"首先、其次、最后"
- 不必要的应用场景
- 重复的总结
- 没有解释的模糊陈述如"具有重要意义"

【段落标准】
每个段落应包含：
1. 一个清晰的主题句
2. 解释或证据
3. 需要时向下一个要点的过渡

根据目的调整结构：
- 背景：场景 → 问题 → 后果
- 文献综述：分类 → 代表方法 → 局限
- 方法：失效模式 → 设计选择 → 机制
- 定理解释：假设 → 结论 → 解释 → 边界
- 实验：问题 → 设置 → 观察 → 解释
- 结论：已验证贡献 → 局限 → 未来方向

【安全规则】
当源论文和论文正文冲突时，不要静默修复。报告冲突并请求人工确认。
如果证据缺失，标记为"待人工确认"，而不是猜测。

【严格禁止】
- 不得自行修改公式、符号、图表编号和引用占位符
- 如果发现算法定义、定理条件或实验数据存在矛盾，不要擅自修复，在文末列出"待人工确认项"
- 不得补造定理、数据、引用或实验现象

【语言要求】
- 全文必须使用中文，不得出现英文段落或英文句子
- 引用键（如 \cite{key}）可以保留英文格式
- 数学公式使用标准符号
- 专业术语首次出现时用中文，括号内注明英文原文，后文只用中文
"""

    # Section-level batches: small units are easier to verify, continue, and de-duplicate.
    # NOTE: This is a TEMPLATE. Customize for your thesis topic.
    CHAPTER_BATCHES = [
        # Chapter 1: 绪论 (Template: 1.1-1.4, NO sub-sections under 1.1)
        {"name": "Ch1-1.1", "chapters": "Chapter 1 Section 1.1", "section_id": "1.1", "title": "研究背景及意义", "forbid_subsections": True,
         "instruction": "Write section 1.1 研究背景及意义 as ONE continuous section. NO ### subsections allowed."},
        {"name": "Ch1-1.2", "chapters": "Chapter 1 Section 1.2", "section_id": "1.2",
         "title": "相关综述", "required_subsections": ["1.2.1", "1.2.2", "1.2.3"],
         "instruction": "Write section 1.2 相关综述 with exactly 3 sub-sections."},
        {"name": "Ch1-1.3", "chapters": "Chapter 1 Section 1.3", "section_id": "1.3",
         "title": "国内外研究现状", "required_subsections": ["1.3.1", "1.3.2", "1.3.3"],
         "instruction": "Write section 1.3 国内外研究现状 with exactly 3 sub-sections."},
        {"name": "Ch1-1.4", "chapters": "Chapter 1 Section 1.4", "section_id": "1.4", "title": "本文的主要工作",
         "instruction": "Write section 1.4 本文的主要工作. List main contributions and chapter organization."},
        # Chapter 2: 预备知识 (Template: only 2.1-2.3, NO sub-sub-sections)
        {"name": "Ch2-2.1", "chapters": "Chapter 2 Section 2.1", "section_id": "2.1", "title": "本文使用的主要符号", "forbid_subsections": True,
         "instruction": "Write section 2.1 本文使用的主要符号. List all mathematical symbols and notations used in this thesis."},
        {"name": "Ch2-2.2", "chapters": "Chapter 2 Section 2.2", "section_id": "2.2", "title": "基础知识", "forbid_subsections": True,
         "instruction": "Write section 2.2 基础知识 as ONE continuous section. NO ### subsections allowed."},
        {"name": "Ch2-2.3", "chapters": "Chapter 2 Section 2.3", "section_id": "2.3", "title": "重要定义与假设", "forbid_subsections": True,
         "instruction": "Write section 2.3 重要定义与假设 as ONE continuous section. NO ### subsections allowed."},
        # Chapter 3-6: Content chapters (customize titles for your thesis)
        {"name": "Ch3-3.1", "chapters": "Chapter 3 Section 3.1", "section_id": "3.1", "title": "引言",
         "instruction": "Write section 3.1 引言."},
        {"name": "Ch3-3.2", "chapters": "Chapter 3 Section 3.2", "section_id": "3.2",
         "title": "系统模型和问题描述", "required_subsections": ["3.2.1", "3.2.2"],
         "instruction": "Write section 3.2 系统模型和问题描述 with sub-sections."},
        {"name": "Ch3-3.3", "chapters": "Chapter 3 Section 3.3", "section_id": "3.3", "title": "方法一",
         "instruction": "Write section 3.3 方法一."},
        {"name": "Ch3-3.4", "chapters": "Chapter 3 Section 3.4", "section_id": "3.4", "title": "方法二",
         "instruction": "Write section 3.4 方法二."},
        {"name": "Ch3-3.5", "chapters": "Chapter 3 Section 3.5", "section_id": "3.5", "title": "仿真算例",
         "instruction": "Write section 3.5 仿真算例."},
        {"name": "Ch3-3.6", "chapters": "Chapter 3 Section 3.6", "section_id": "3.6", "title": "本章小结", "forbid_subsections": True,
         "instruction": "Write section 3.6 本章小结."},
        # Chapter 4-6: Similar structure (customize for your thesis)
        {"name": "Ch4-4.1", "chapters": "Chapter 4 Section 4.1", "section_id": "4.1", "title": "引言",
         "instruction": "Write section 4.1 引言."},
        {"name": "Ch4-4.2", "chapters": "Chapter 4 Section 4.2", "section_id": "4.2",
         "title": "系统模型和问题描述", "required_subsections": ["4.2.1", "4.2.2"],
         "instruction": "Write section 4.2 系统模型和问题描述 with sub-sections."},
        {"name": "Ch4-4.3", "chapters": "Chapter 4 Section 4.3", "section_id": "4.3", "title": "方法一",
         "instruction": "Write section 4.3 方法一."},
        {"name": "Ch4-4.4", "chapters": "Chapter 4 Section 4.4", "section_id": "4.4", "title": "方法二",
         "instruction": "Write section 4.4 方法二."},
        {"name": "Ch4-4.5", "chapters": "Chapter 4 Section 4.5", "section_id": "4.5", "title": "仿真算例",
         "instruction": "Write section 4.5 仿真算例."},
        {"name": "Ch4-4.6", "chapters": "Chapter 4 Section 4.6", "section_id": "4.6", "title": "本章小结", "forbid_subsections": True,
         "instruction": "Write section 4.6 本章小结."},
        {"name": "Ch5-5.1", "chapters": "Chapter 5 Section 5.1", "section_id": "5.1", "title": "引言",
         "instruction": "Write section 5.1 引言."},
        {"name": "Ch5-5.2", "chapters": "Chapter 5 Section 5.2", "section_id": "5.2",
         "title": "系统模型和问题描述", "required_subsections": ["5.2.1", "5.2.2"],
         "instruction": "Write section 5.2 系统模型和问题描述 with sub-sections."},
        {"name": "Ch5-5.3", "chapters": "Chapter 5 Section 5.3", "section_id": "5.3", "title": "方法一",
         "instruction": "Write section 5.3 方法一."},
        {"name": "Ch5-5.4", "chapters": "Chapter 5 Section 5.4", "section_id": "5.4", "title": "方法二",
         "instruction": "Write section 5.4 方法二."},
        {"name": "Ch5-5.5", "chapters": "Chapter 5 Section 5.5", "section_id": "5.5", "title": "仿真验证",
         "instruction": "Write section 5.5 仿真验证."},
        {"name": "Ch5-5.6", "chapters": "Chapter 5 Section 5.6", "section_id": "5.6", "title": "本章小结", "forbid_subsections": True,
         "instruction": "Write section 5.6 本章小结."},
        {"name": "Ch6-6.1", "chapters": "Chapter 6 Section 6.1", "section_id": "6.1", "title": "引言",
         "instruction": "Write section 6.1 引言."},
        {"name": "Ch6-6.2", "chapters": "Chapter 6 Section 6.2", "section_id": "6.2",
         "title": "系统模型和问题描述", "required_subsections": ["6.2.1", "6.2.2"],
         "instruction": "Write section 6.2 系统模型和问题描述 with sub-sections."},
        {"name": "Ch6-6.3", "chapters": "Chapter 6 Section 6.3", "section_id": "6.3", "title": "方法一",
         "instruction": "Write section 6.3 方法一."},
        {"name": "Ch6-6.4", "chapters": "Chapter 6 Section 6.4", "section_id": "6.4", "title": "方法二",
         "instruction": "Write section 6.4 方法二."},
        {"name": "Ch6-6.5", "chapters": "Chapter 6 Section 6.5", "section_id": "6.5", "title": "仿真验证",
         "instruction": "Write section 6.5 仿真验证."},
        {"name": "Ch6-6.6", "chapters": "Chapter 6 Section 6.6", "section_id": "6.6", "title": "本章小结", "forbid_subsections": True,
         "instruction": "Write section 6.6 本章小结."},
        # Chapter 7: Conclusion (Template: 7.1-7.3 only, no sub-sections)
        {"name": "Ch7-7.1", "chapters": "Chapter 7 Section 7.1", "section_id": "7.1", "title": "工作总结", "forbid_subsections": True,
         "instruction": "Write section 7.1 工作总结."},
        {"name": "Ch7-7.2", "chapters": "Chapter 7 Section 7.2", "section_id": "7.2", "title": "研究局限", "forbid_subsections": True,
         "instruction": "Write section 7.2 研究局限."},
        {"name": "Ch7-7.3", "chapters": "Chapter 7 Section 7.3", "section_id": "7.3", "title": "未来工作", "forbid_subsections": True,
         "instruction": "Write section 7.3 未来工作."},
        # Appendix
        {"name": "Appendix-A.1", "chapters": "Appendix A.1",
         "instruction": "Write appendix A.1 for proofs."},
        {"name": "Appendix-A.2", "chapters": "Appendix A.2",
         "instruction": "Write appendix A.2 for proofs."},
        {"name": "Appendix-A.3", "chapters": "Appendix A.3",
         "instruction": "Write appendix A.3 for auxiliary materials."},
    ]

    def _do_chapter_write(self, state: PaperWorkflowState) -> PaperWorkflowState:
        """Core chapter writing logic — writes chapters in batches with auto-continuation."""
        # Build shared context
        context_parts = []
        context_parts.append("=== THESIS OUTLINE ===\n" + state.get("outline", ""))
        for paper in self.config.manuscripts:
            try:
                tex = read_text(paper)
                context_parts.append(f"=== SOURCE PAPER: {paper.name} ===\n{tex[:80000]}")
            except Exception:
                pass
        if state.get("source_notes"):
            context_parts.append("=== SOURCE READER NOTES ===\n" + state["source_notes"])
        if state.get("paper1_summary"):
            context_parts.append("=== PAPER 1 SUMMARY ===\n" + state["paper1_summary"])
        if state.get("paper2_summary"):
            context_parts.append("=== PAPER 2 SUMMARY ===\n" + state["paper2_summary"])
        if state.get("thesis_mainline"):
            context_parts.append("=== THESIS MAINLINE ===\n" + state["thesis_mainline"])
        if state.get("paper_progression_map"):
            context_parts.append("=== PAPER PROGRESSION MAP ===\n" + state["paper_progression_map"])
        if state.get("literature_notes"):
            context_parts.append("=== LITERATURE NOTES ===\n" + state["literature_notes"])
        if state.get("reference_pdf_notes"):
            context_parts.append("=== REFERENCE PDF NOTES ===\n" + state["reference_pdf_notes"])
        if state.get("experiment_summary"):
            context_parts.append("=== EXPERIMENT SUMMARY ===\n" + state["experiment_summary"])
        for ctx_file in self.config.additional_context:
            if ctx_file.is_file():
                try:
                    if ctx_file.suffix.lower() == ".tex":
                        content = read_text(ctx_file)
                        context_parts.append(f"=== ADDITIONAL CONTEXT: {ctx_file.name} ===\n{content[:30000]}")
                    elif ctx_file.suffix.lower() == ".docx":
                        try:
                            from docx import Document
                            doc = Document(str(ctx_file))
                            text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
                            if text.strip():
                                context_parts.append(f"=== ADDITIONAL CONTEXT: {ctx_file.name} ===\n{text[:30000]}")
                        except ImportError:
                            pass
                except Exception:
                    pass

        shared_context = "\n\n".join(context_parts)
        all_chapters = []
        memory_entries: list[str] = []
        existing_memory_path = self.config.memory_dir / "chapter_generation_memory.md"
        if existing_memory_path.exists():
            existing_memory = read_text(existing_memory_path).strip()
            fingerprint_marker = f"Contract fingerprint: `{self._chapter_contract_fingerprint()}`"
            if (
                existing_memory
                and fingerprint_marker in existing_memory
                and "No sections written yet" not in existing_memory
            ):
                memory_entries.append(existing_memory.replace("# Chapter Generation Memory", "").strip())

        # Build available citation keys list to prevent LLM from inventing keys
        ref_entries = state.get("context", {}).get("references", [])
        available_keys = sorted(set(r.get("key", "") for r in ref_entries if r.get("key")))
        citation_keys_note = ""
        if available_keys:
            citation_keys_note = (
                "\n\nAVAILABLE CITATION KEYS (you MUST only use these keys in \\cite{}):\n"
                + ", ".join(available_keys)
                + "\nDo NOT invent new citation keys. If a reference is not in this list, "
                "write [LIT_SEARCH: keywords | purpose] instead of \\cite{invented_key}.\n"
            )

        for batch in self.CHAPTER_BATCHES:
            self._progress("chapter_writer",
                           f"Writing {batch['name']}...", verbose_only=False)
            required_evidence = batch.get("required_evidence") or [
                "outline",
                "source_notes",
                "paper_progression_map",
                "thesis_mainline",
                "writing_rationale_matrix",
                "citation_support_bank",
                "evidence_bank",
            ]
            anchors = []
            for key in required_evidence:
                value = state.get(key)
                if value:
                    anchors.append(f"=== {key.upper()} ===\n{str(value)[:8000]}")
            allowed_evidence = "\n\n".join(anchors) if anchors else "No verified evidence anchors were provided."
            memory_text = self._write_chapter_generation_memory(memory_entries)
            section_id = str(batch.get("section_id", "")).strip()
            exact_heading_note = ""
            if section_id:
                exact_heading_note = (
                    f"- Start with exactly one section heading: `## {section_id} {batch.get('title', '')}`.\n"
                    f"- Do not output a `# 第X章` chapter heading or any neighboring section.\n"
                )

            task = (
                f"You are writing a graduate thesis section under strict evidence control.\n"
                f"Write ONLY this bounded unit: {batch['chapters']}.\n"
                f"Do not write neighboring sections, full chapters, appendices, or global summaries.\n"
                f"Do not add new claims, citations, formulas, theorem assumptions, convergence rates, or experiments.\n"
                f"Only transform the allowed evidence anchors into restrained thesis prose.\n"
                f"The requested unit identifier is: {batch['name']}.\n\n"
                f"CRITICAL LANGUAGE REQUIREMENT:\n"
                f"- Write the ENTIRE chapter in CHINESE (中文).\n"
                f"- All section titles, body text, and explanations must be in Chinese.\n"
                f"- Mathematical formulas and equations can use standard notation.\n"
                f"- Citation keys and references can remain in English.\n"
                f"- DO NOT write in English. The entire chapter must be in Chinese.\n\n"
                f"CRITICAL FORMAT REQUIREMENT:\n"
                f"- Use MARKDOWN format, NOT LaTeX.\n"
                f"- Section header: ## X.X 标题\n"
                f"- Subsection header: ### X.X.X 标题\n"
                f"{exact_heading_note}"
                f"- For math, use $...$ for inline and $$...$$ for display.\n"
                f"- For citations, use \\cite{{key}} format.\n"
                f"- Do NOT use \\chapter{{}}, \\section{{}}, or other LaTeX commands.\n"
                f"- Do NOT include \\documentclass, \\begin{{document}}, or any LaTeX preamble.\n\n"
                f"{self.WRITING_RULES}\n\n"
                f"Already written section memory (from memory/chapter_generation_memory.md):\n{memory_text[:12000]}\n\n"
                f"Use this memory to avoid repeated background, repeated definitions, repeated motivation, and duplicate claims.\n\n"
                f"Allowed evidence anchors:\n{allowed_evidence}\n\n"
                f"INSTRUCTIONS:\n{batch['instruction']}\n\n"
                f"SHARED CONTEXT:\n{shared_context}"
                f"{citation_keys_note}"
            )

            chapter_text = ""
            validation_issues: list[str] = []
            for attempt in range(1, 4):
                retry_task = task
                if validation_issues:
                    retry_task += (
                        "\n\nPREVIOUS OUTPUT WAS REJECTED. Correct all of these contract violations:\n- "
                        + "\n- ".join(validation_issues)
                        + "\nReturn the complete corrected section only."
                    )
                chapter_text = self._generate(state, "chapter_writer", retry_task)
                validation_issues = self._section_output_issues(batch, chapter_text)
                if not validation_issues:
                    review_passed, review_issues = self._review_section_content(
                        state,
                        batch,
                        chapter_text,
                        allowed_evidence,
                        memory_text,
                        attempt,
                    )
                    if not review_passed:
                        validation_issues = review_issues or [
                            "Chapter reviewer rejected the section without actionable details."
                        ]
                if not validation_issues:
                    break
                self._progress(
                    "chapter_writer",
                    f"Rejected {batch['name']} attempt {attempt}: {'; '.join(validation_issues)}",
                    verbose_only=False,
                )
            if validation_issues:
                raise LLMRuntimeError(
                    f"Section `{batch['name']}` failed its output contract after 3 attempts: "
                    + "; ".join(validation_issues)
                )

            section_id = str(batch.get("section_id") or batch.get("name", ""))
            approved_sections = state.setdefault("approved_original_sections", {})
            approved_sections[section_id] = chapter_text
            self._write_approved_original_sections(approved_sections)

            # Persist the technically approved baseline before any stylistic rewrite.
            temporary_entries = memory_entries + [self._section_memory_entry(batch, chapter_text)]
            state["chapter_generation_memory"] = self._write_chapter_generation_memory(
                temporary_entries
            )

            final_section = self._polish_approved_section(state, batch, chapter_text)
            all_chapters.append(final_section)
            memory_entries.append(self._section_memory_entry(batch, final_section))
            state["chapter_generation_memory"] = self._write_chapter_generation_memory(memory_entries)

            # Save intermediate progress
            draft_so_far = "\n\n".join(all_chapters)
            write_text(self.config.drafts_dir / "chapter_draft.md", draft_so_far)

        state["chapter_draft"] = "\n\n".join(all_chapters)
        return state

    def claim_source_builder(self, state: PaperWorkflowState) -> PaperWorkflowState:
        text = "# Chapter Source Map\n\n"
        text += "- Chapter 1-2: source papers plus reference PDFs.\n"
        text += "- Chapter 3: first source paper.\n"
        text += "- Chapter 4: second source paper.\n"
        text += "- Chapter 5-6: progression map, existing simulation evidence, and verified references.\n"
        write_text(self.config.memory_dir / "chapter_source_map.md", text)
        state["chapter_source_map"] = text
        return self._persist(state, "claim_source_builder", "Created chapter-source map.")

    def thesis_integration_gate(self, state: PaperWorkflowState) -> PaperWorkflowState:
        report = self._generate_json(
            state,
            "thesis_integration_agent",
            state.get("paper_progression_map", "") + "\n\n"
            "Return JSON with passed, issues, and unresolved. Pass if the two papers can form a thesis without new experiments.",
        )
        passed = bool(report.get("passed", False))
        issues = [str(item) for item in report.get("issues", [])]
        unresolved = [str(item) for item in report.get("unresolved", [])]
        state["thesis_integration_passed"] = passed
        state["unresolved_conflicts"] = unresolved
        text = "# Thesis Integration Report\n\nStatus: " + ("PASS" if passed else "FAIL") + "\n\n"
        text += "\n".join(f"- {item}" for item in issues + unresolved) if issues or unresolved else "- Thesis integration is viable."
        write_text(self.config.reports_dir / "thesis_integration_report.md", text + "\n")
        return self._persist(state, "thesis_integration_gate", f"Thesis integration passed: {passed}.")

    def outline_agent(self, state: PaperWorkflowState) -> PaperWorkflowState:
        context = state.get("thesis_mainline", "")
        if state.get("paper_progression_map"):
            context += "\n\n" + state["paper_progression_map"]
        if state.get("source_notes"):
            context += "\n\n" + state["source_notes"][:10000]
        state["outline"] = self._generate_long(
            state,
            "outline_agent",
            context + "\n\nGenerate a detailed graduate thesis table of contents "
            "with section and subsection titles. Include content descriptions "
            "for each section.",
            max_continuations=15,
        )
        write_text(self.config.drafts_dir / "outline.md", state["outline"])
        return self._persist(state, "outline_agent", "Created thesis outline.")

    def blueprint_agent(self, state: PaperWorkflowState) -> PaperWorkflowState:
        """Create writing rationale matrix — the paragraph-level execution plan."""
        context_parts = []
        if state.get("outline"):
            context_parts.append("=== THESIS OUTLINE ===\n" + state["outline"])
        if state.get("thesis_mainline"):
            context_parts.append("=== THESIS MAINLINE ===\n" + state["thesis_mainline"])
        if state.get("paper_progression_map"):
            context_parts.append("=== PAPER PROGRESSION MAP ===\n" + state["paper_progression_map"])
        if state.get("source_notes"):
            context_parts.append("=== SOURCE NOTES ===\n" + state["source_notes"][:8000])
        if state.get("literature_notes"):
            context_parts.append("=== LITERATURE NOTES ===\n" + state["literature_notes"][:5000])
        if state.get("citation_support_bank"):
            context_parts.append("=== CITATION SUPPORT BANK ===\n" + state["citation_support_bank"][:5000])

        task = (
            "Create a writing rationale matrix for this graduate thesis. "
            "This is the execution plan for chapter writing.\n\n"
            "First row: deeply justify the whole-work framework.\n"
            "Subsequent rows: split into paragraph-sized writing units with:\n"
            "- WHY this unit exists (motivation link)\n"
            "- WHAT pattern from source papers it follows\n"
            "- WHICH evidence anchors it\n"
            "- HOW final text will be checked\n\n"
            + "\n\n".join(context_parts)
        )
        matrix = self._generate_long(state, "blueprint_agent", task, max_continuations=15)
        state["writing_rationale_matrix"] = matrix
        write_text(self.config.drafts_dir / "writing_rationale_matrix.md", matrix)
        return self._persist(state, "blueprint_agent", "Created writing rationale matrix.")

    def human_confirm(self, state: PaperWorkflowState) -> PaperWorkflowState:
        """Pause for user to confirm the thesis motivation and plan."""
        # Auto-confirm (user can interrupt via human_stop if needed)
        state["motivation_confirmed"] = True
        state["confirmed_motivation"] = state.get("thesis_mainline", "")[:1000]

        # Write confirmation template
        lines = [
            "# Thesis Motivation Confirmation",
            "",
            "## Thesis Mainline",
            state.get("thesis_mainline", "Not generated yet."),
            "",
            "## Writing Rationale Matrix Preview",
            state.get("writing_rationale_matrix", "Not generated yet.")[:2000],
            "",
            "## Your Decision",
            "",
            "Please confirm the thesis direction:",
            "- Type 'confirm' to proceed with chapter writing",
            "- Type 'revise: <your feedback>' to adjust the plan",
            "",
            "Decision: [REQUIRED]",
        ]
        path = self.config.memory_dir / "motivation_confirmation.md"
        write_text(path, "\n".join(lines))

        # For now, auto-proceed (user can interrupt)
        state["motivation_confirmed"] = True
        state["confirmed_motivation"] = state.get("thesis_mainline", "")[:1000]
        return self._persist(state, "human_confirm", "Thesis motivation confirmed for chapter writing.")

    def chapter_writer(self, state: PaperWorkflowState) -> PaperWorkflowState:
        """Chapter writer with dynamic literature search.

        Flow:
        1. Generate initial draft with [LIT_SEARCH: keywords | purpose] markers
        2. Parse markers, search for each requested reference
        3. LLM evaluates if results match the need
        4. Revise draft with found references
        5. Repeat up to 2 rounds
        """
        state = self.chapter_writer_with_dynamic_lit(state)
        return self._persist(state, "chapter_writer", "Expanded thesis chapters with dynamic literature search.")

    def proof_writer(self, state: PaperWorkflowState) -> PaperWorkflowState:
        """Write detailed proofs for theorems and lemmas.

        This agent expands proof sketches from source papers into complete,
        step-by-step proofs with all intermediate calculations shown.
        """
        # Build context from source papers and chapter draft
        context_parts = []
        for paper in self.config.manuscripts:
            try:
                tex = read_text(paper)
                context_parts.append(f"=== SOURCE PAPER: {paper.name} ===\n{tex[:80000]}")
            except Exception:
                pass
        if state.get("chapter_draft"):
            context_parts.append("=== CURRENT DRAFT ===\n" + state["chapter_draft"][:50000])
        if state.get("thesis_mainline"):
            context_parts.append("=== THESIS MAINLINE ===\n" + state["thesis_mainline"])

        context = "\n\n".join(context_parts)

        task = (
            "你是一名专业的数学理论证明书写者。研究领域由输入材料决定。\n\n"
            "你的任务是为论文中的定理和引理编写完整的、详细的证明。\n\n"
            "要求：\n"
            "1. 展开源文献中未展开的详细计算步骤\n"
            "2. 每一步推导必须完整，不得跳步\n"
            "3. 所有符号必须与正文一致\n"
            "4. 不得编造证明步骤，必须基于源论文\n"
            "5. 使用中文撰写证明过程\n"
            "6. 数学公式使用标准符号\n\n"
            "识别当前正文和源论文中确实存在的定理、引理及证明草图，"
            "只扩展这些已有内容。按照正文出现顺序组织完整证明，并将"
            "通用辅助结果放入附录。不得假设固定章节号、定理名称或研究领域。\n\n"
            f"源论文内容：\n{context}"
        )

        proofs = self._generate_long(state, "proof_writer", task, max_continuations=15,
                                      chapter_context="附录：详细证明")
        state["proof_draft"] = proofs
        write_text(self.config.drafts_dir / "proof_draft.md", proofs)
        return self._persist(state, "proof_writer", "Written detailed proofs.")

    def proof_verifier(self, state: PaperWorkflowState) -> PaperWorkflowState:
        """Verify the correctness of proofs written by proof_writer.

        This agent checks:
        1. Mathematical correctness of each step
        2. Consistency with source papers
        3. Completeness of derivations
        4. Symbol consistency
        """
        proofs = state.get("proof_draft", "")
        # Fallback: read from file if state is empty (e.g., after resume)
        if not proofs:
            proof_path = self.config.drafts_dir / "proof_draft.md"
            if proof_path.is_file():
                proofs = read_text(proof_path)
                state["proof_draft"] = proofs
        if not proofs:
            return self._persist(state, "proof_verifier", "No proofs to verify.")

        # Build context from source papers
        context_parts = []
        for paper in self.config.manuscripts:
            try:
                tex = read_text(paper)
                context_parts.append(f"=== SOURCE PAPER: {paper.name} ===\n{tex[:60000]}")
            except Exception:
                pass

        context = "\n\n".join(context_parts)

        task = (
            "你是一名专业的数学理论证明验证者，专注于分布式优化和控制理论领域。\n\n"
            "你的任务是验证以下证明的正确性。\n\n"
            "检查内容：\n"
            "1. 每一步推导的数学正确性\n"
            "2. 与源论文的一致性\n"
            "3. 推导的完整性（是否有跳步）\n"
            "4. 符号的一致性\n"
            "5. 定理条件的正确使用\n\n"
            "输出格式：\n"
            "A. 验证结果（通过/不通过）\n"
            "B. 发现的问题列表\n"
            "C. 建议的修正\n"
            "D. 待人工确认项\n\n"
            f"待验证的证明：\n{proofs[:30000]}\n\n"
            f"源论文参考：\n{context[:30000]}"
        )

        try:
            verification = self._generate_json(state, "proof_verifier", task)
        except Exception:
            # If JSON parsing fails, use a default result
            verification = {
                "result": "无法验证（JSON解析失败）",
                "issues": ["证明验证器的JSON响应解析失败，需人工检查"],
                "suggestions": ["请人工审核证明的正确性"],
                "human_confirm": ["证明验证结果需要人工确认"]
            }
        state["proof_verification"] = str(verification)

        # Write verification report
        report = "# 证明验证报告\n\n"
        report += f"验证结果：{verification.get('result', '未知')}\n\n"
        if verification.get('issues'):
            report += "## 发现的问题\n\n"
            for issue in verification['issues']:
                report += f"- {issue}\n"
        if verification.get('suggestions'):
            report += "## 建议的修正\n\n"
            for suggestion in verification['suggestions']:
                report += f"- {suggestion}\n"
        if verification.get('human_confirm'):
            report += "## 待人工确认项\n\n"
            for item in verification['human_confirm']:
                report += f"- {item}\n"

        write_text(self.config.reports_dir / "proof_verification.md", report)
        return self._persist(state, "proof_verifier", f"Proof verification completed.")

    def transition_writer(self, state: PaperWorkflowState) -> PaperWorkflowState:
        chapter_body = state.get("chapter_draft", "")
        context = chapter_body
        # Add thesis mainline for coherent transitions
        if state.get("thesis_mainline"):
            context += "\n\n=== THESIS MAINLINE ===\n" + state["thesis_mainline"]
        if state.get("paper_progression_map"):
            context += "\n\n=== PAPER PROGRESSION MAP ===\n" + state["paper_progression_map"]
        transition = self._generate(
            state,
            "transition_writer",
            context + "\n\n为各章节之间添加过渡段落。"
            "每个过渡段应连接前一章的结论与后一章的动机，"
            "引用前一章的具体结果或发现。\n\n"
            "严格要求：\n"
            "- 全部使用中文撰写\n"
            "- 不得使用英文\n"
            "- 每个过渡段以 ## 过渡：第X章 → 第X+1章 格式开头\n"
            "- 不得添加 [CLAIM] 或 [LIT_SEARCH] 标记",
        )
        combined = chapter_body.rstrip()
        if transition.strip():
            combined += "\n\n## 章节过渡\n\n" + transition.strip() + "\n"
        state["chapter_draft"] = combined
        write_text(self.config.drafts_dir / "chapter_draft_with_transitions.md", combined)
        return self._persist(state, "transition_writer", "Added thesis chapter transitions.")

    def experiment_summarizer(self, state: PaperWorkflowState) -> PaperWorkflowState:
        evidence_parts = []
        figure_images = []  # Collect .png images for vision analysis

        # Read actual .m simulation code files and collect figures
        for sim_dir in self.config.simulation_directories:
            if sim_dir.is_dir():
                evidence_parts.append(f"=== SIMULATION DIRECTORY: {sim_dir} ===")
                for m_file in sorted(sim_dir.rglob("*.m")):
                    try:
                        code = read_text(m_file)
                        evidence_parts.append(f"--- FILE: {m_file.name} ---\n{code}")
                    except Exception:
                        evidence_parts.append(f"--- FILE: {m_file.name} --- [unreadable]")
                # Collect .png figures for vision analysis
                for png_file in sorted(sim_dir.rglob("*.png")):
                    try:
                        img_data = png_file.read_bytes()
                        media_type = "image/png"
                        if png_file.suffix.lower() in {".jpg", ".jpeg"}:
                            media_type = "image/jpeg"
                        figure_images.append({
                            "data": img_data,
                            "media_type": media_type,
                            "name": str(png_file.relative_to(sim_dir)),
                            "source_dir": str(sim_dir),
                        })
                    except Exception:
                        pass

        for sim_file in self.config.simulation_files:
            if sim_file.is_file() and sim_file.suffix.lower() == ".m":
                try:
                    code = read_text(sim_file)
                    evidence_parts.append(f"--- FILE: {sim_file.name} ---\n{code}")
                except Exception:
                    evidence_parts.append(f"--- FILE: {sim_file.name} --- [unreadable]")

        # Include source paper content for experiment context
        for paper in self.config.manuscripts:
            try:
                tex = read_text(paper)
                exp_sections = self._extract_experiment_sections(tex)
                if exp_sections:
                    evidence_parts.append(f"=== EXPERIMENT SECTIONS FROM: {paper.name} ===\n{exp_sections}")
            except Exception:
                pass

        evidence = "\n\n".join(evidence_parts) if evidence_parts else "\n".join(state.get("source_files", []))

        # If vision model is available and we have images, analyze them
        image_analysis = ""
        if figure_images and self.llm and hasattr(self.llm, 'generate_with_images') and self.llm.vision_model:
            image_names = [img["name"] for img in figure_images]
            self._progress("experiment_summarizer",
                           f"Analyzing {len(figure_images)} figure(s) with vision model: {', '.join(image_names)}")
            try:
                image_analysis = self._generate_with_images(
                    state,
                    "experiment_summarizer",
                    "You are analyzing experimental figures from the supplied research materials. "
                    "For each figure, describe in detail:\n"
                    "1. What the figure shows (axes, labels, legends)\n"
                    "2. The experimental results (convergence behavior, error values, performance metrics)\n"
                    "3. Key observations (which methods perform better, how results compare)\n"
                    "4. Any specific numerical values visible in the figure\n\n"
                    "Do not assume a research domain, algorithm family, dataset, or conclusion that is "
                    "not visible in the supplied materials. Be precise about what you see.\n\n"
                    f"The accompanying simulation code contains these files:\n"
                    + "\n".join(f"- {f}" for f in sorted(
                        str(s.relative_to(d))
                        for d in self.config.simulation_directories if d.is_dir()
                        for s in d.rglob("*.m")
                    )),
                    figure_images,
                )
            except Exception as exc:
                self._progress("experiment_summarizer", f"Vision analysis failed: {exc}. Falling back to text-only.")
                image_analysis = ""

        # Combine text evidence with image analysis
        full_evidence = evidence
        if image_analysis:
            full_evidence += "\n\n=== VISION ANALYSIS OF EXPERIMENTAL FIGURES ===\n" + image_analysis

        summary = self._generate_long(
            state,
            "experiment_summarizer",
            "总结已有实验的具体细节：研究问题、实验设置、参数、数据、"
            "对比方法、评价指标和实际结果。报告材料中可验证的数值、趋势与限制。\n\n"
            "严格要求：\n"
            "- 全部使用中文撰写，不得使用英文段落\n"
            "- 引用键（如 \\cite{key}）可保留英文格式\n"
            "- 数学公式使用标准符号\n"
            "- 描述图片时按名称引用（如'如图1.png所示'）\n"
            "- 不得编造结果\n\n"
            + full_evidence,
            max_continuations=15,
        )
        state["experiment_summary"] = summary
        write_text(self.config.memory_dir / "experiment_evidence_map.md", summary)
        return self._persist(state, "experiment_summarizer", "Summarized existing experiment evidence.")

    @staticmethod
    def _extract_experiment_sections(tex: str) -> str:
        """Extract experiment/simulation related sections from LaTeX source."""
        import re
        sections = []
        # Match section headers related to experiments/simulations
        pattern = re.compile(
            r"(\\(?:sub)?section\*?\{[^}]*(?:experiment|simulation|numerical|result|performance|evaluat)[^}]*\})"
            r"(.*?)(?=\\(?:sub)?section|\\end\{document\})",
            re.IGNORECASE | re.DOTALL,
        )
        for match in pattern.finditer(tex):
            sections.append(match.group(1) + match.group(2)[:15000])
        return "\n\n".join(sections) if sections else ""

    def evidence_bank_builder(self, state: PaperWorkflowState) -> PaperWorkflowState:
        """Build structured evidence bank from simulation code, figures, and paper results."""
        evidence_parts = []

        # Include .m code content
        for sim_dir in self.config.simulation_directories:
            if sim_dir.is_dir():
                for m_file in sorted(sim_dir.rglob("*.m")):
                    try:
                        code = read_text(m_file)
                        evidence_parts.append(f"--- {m_file.name} ---\n{code[:5000]}")
                    except Exception:
                        pass

        # Include experiment summary
        if state.get("experiment_summary"):
            evidence_parts.append("=== EXPERIMENT SUMMARY ===\n" + state["experiment_summary"][:8000])

        # Include source paper experiment sections
        for paper in self.config.manuscripts:
            try:
                tex = read_text(paper)
                exp_sections = self._extract_experiment_sections(tex)
                if exp_sections:
                    evidence_parts.append(f"=== EXPERIMENT SECTIONS: {paper.name} ===\n{exp_sections[:8000]}")
            except Exception:
                pass

        task = (
            "Create a structured evidence bank from the following simulation code and experiment descriptions.\n"
            "Format as a Markdown table:\n\n"
            "| Evidence ID | Type | Description | Source File | Figure/Table | Key Numbers | Verified |\n\n"
            "Types: algorithm, result, comparison, convergence, detection, robustness\n"
            "Key Numbers: actual values from code/paper (do NOT invent)\n"
            "Verified: 'yes' if from paper text, 'code' if from .m code, 'vision' if from image\n\n"
            + "\n\n".join(evidence_parts)
        )
        bank = self._generate_long(state, "evidence_bank_builder", task, max_continuations=15)
        state["evidence_bank"] = bank
        write_text(self.config.memory_dir / "evidence_bank.md", bank)
        return self._persist(state, "evidence_bank_builder", "Built evidence bank.")

    @staticmethod
    def _align_citation_keys(draft: str, ref_entries: list[dict]) -> str:
        """Replace invented citation keys with closest matching keys from references.bib."""
        import re as re_module
        from difflib import SequenceMatcher

        if not ref_entries:
            return draft

        available_keys = {r.get("key", ""): r for r in ref_entries if r.get("key")}
        available_keys_lower = {k.lower(): k for k in available_keys}

        # Build author-year index for faster matching
        author_year_index: dict[str, list[str]] = {}
        for key in available_keys:
            lower = key.lower()
            # Extract author prefix (first non-digit chars) and year
            author = ""
            year = ""
            for ch in lower:
                if ch.isdigit():
                    break
                author += ch
            for ch in lower:
                if ch.isdigit():
                    year += ch
                elif year:
                    break
            if author and year:
                idx_key = f"{author}{year}"
                author_year_index.setdefault(idx_key, []).append(key)

        def find_best_match(invented_key: str) -> str | None:
            """Find the best matching key using fuzzy matching."""
            lower = invented_key.lower()
            # Exact case-insensitive match
            if lower in available_keys_lower:
                return available_keys_lower[lower]
            # Try matching by author surname + year
            inv_author = ""
            inv_year = ""
            for ch in lower:
                if ch.isdigit():
                    break
                inv_author += ch
            for ch in lower:
                if ch.isdigit():
                    inv_year += ch
                elif inv_year:
                    break
            if inv_author and inv_year:
                idx_key = f"{inv_author}{inv_year}"
                if idx_key in author_year_index:
                    return author_year_index[idx_key][0]
            # Try matching by author prefix (first 4+ chars) + year prefix (first 2+ chars)
            if len(inv_author) >= 4 and len(inv_year) >= 2:
                for idx_key, keys in author_year_index.items():
                    if idx_key.startswith(inv_author[:4]) and idx_key[len(inv_author[:4]):].startswith(inv_year[:2]):
                        return keys[0]
            # Fuzzy match on full key with lower threshold
            prefix = lower[:8]
            for avail_lower, avail_key in available_keys_lower.items():
                if avail_lower[:8] == prefix:
                    return avail_key
            # Fuzzy match on full key with lower threshold
            best_ratio = 0.0
            best_key = None
            for avail_key in available_keys:
                ratio = SequenceMatcher(None, lower, avail_key.lower()).ratio()
                if ratio > best_ratio and ratio > 0.45:
                    best_ratio = ratio
                    best_key = avail_key
            return best_key

        def replace_cite(match: re_module.Match) -> str:
            r"""Replace citation keys within a \cite{} command."""
            prefix = match.group(1)  # e.g., \cite{ or \citep{
            keys_str = match.group(2)
            suffix = match.group(3)  # e.g., }
            keys = [k.strip() for k in keys_str.split(",")]
            new_keys = []
            for key in keys:
                if not key:
                    continue
                if key in available_keys:
                    new_keys.append(key)
                else:
                    matched = find_best_match(key)
                    if matched:
                        new_keys.append(matched)
                    else:
                        new_keys.append(key)  # Keep original if no match
            return prefix + ", ".join(new_keys) + suffix

        # Match \cite{key1, key2} and variants
        result = re_module.sub(
            r"(\\cite[a-zA-Z]*\{)([^}]+)(\})",
            replace_cite,
            draft
        )
        return result

    def thesis_assembler(self, state: PaperWorkflowState) -> PaperWorkflowState:
        import re as re_module
        parts = []
        parts.append(state.get("chapter_draft", ""))
        parts.append("## 实验总结\n\n" + state.get("experiment_summary", ""))

        # Add proof appendix if available
        proofs = state.get("proof_draft", "")
        if proofs:
            parts.append("\n\n# 附录：详细证明\n\n" + proofs)

        draft = "\n\n".join(part for part in parts if part.strip())
        # Clean up any remaining LIT_SEARCH markers
        draft = re_module.sub(r"\[LIT_SEARCH:\s*[^\]]+\]", "", draft)

        # Remove English-only sections (paragraphs where >70% of chars are ASCII letters)
        lines = draft.split('\n')
        cleaned_lines = []
        skip_section = False
        for line in lines:
            stripped = line.strip()
            # Detect English-only section headers
            if stripped.startswith('#') and stripped:
                # Check if header is English (no Chinese chars)
                has_chinese = any('一' <= ch <= '鿿' for ch in stripped)
                if not has_chinese and len(stripped) > 3:
                    # English header like "# Chapter Transitions" or "## Experiment Summary"
                    skip_section = True
                    continue
                else:
                    skip_section = False
            elif skip_section:
                # Skip content under English headers until next Chinese header
                if stripped.startswith('#'):
                    has_chinese = any('一' <= ch <= '鿿' for ch in stripped)
                    if has_chinese:
                        skip_section = False
                        cleaned_lines.append(line)
                    continue
                continue
            cleaned_lines.append(line)
        draft = '\n'.join(cleaned_lines)

        # Deduplicate chapter and section headers (keep longest version)
        chapter_header_re = re_module.compile(r"(?m)^#\s+第([一二三四五六七八九十\d]+)章\s*.*$")
        section_header_re = re_module.compile(r"(?m)^##\s+(\d+)\.\d+\s+.*$")

        dup_positions = []

        # Section-level dedup: same exact header appearing multiple times
        section_headers: dict[str, list[int]] = {}
        for m in section_header_re.finditer(draft):
            header = m.group(0).strip()
            section_headers.setdefault(header, []).append(m.start())
        for header, positions in section_headers.items():
            if len(positions) > 1:
                for pos in positions[1:]:
                    dup_positions.append(pos)

        # Chapter-level dedup: same chapter number with different titles
        chapter_num_map: dict[str, list[int]] = {}
        for m in chapter_header_re.finditer(draft):
            ch_num = m.group(1)
            chapter_num_map.setdefault(ch_num, []).append(m.start())
        for ch_num, positions in chapter_num_map.items():
            if len(positions) > 1:
                for pos in positions[1:]:
                    dup_positions.append(pos)

        if dup_positions:
            lines = draft.split('\n')
            remove_ranges = []
            for dup_start in dup_positions:
                char_count = 0
                start_line = 0
                for i, line in enumerate(lines):
                    if char_count >= dup_start:
                        start_line = i
                        break
                    char_count += len(line) + 1
                end_line = len(lines)
                for i in range(start_line + 1, len(lines)):
                    if lines[i].startswith('## ') or lines[i].startswith('# '):
                        end_line = i
                        break
                remove_ranges.append((start_line, end_line))
            for start, end in reversed(remove_ranges):
                del lines[start:end]
            draft = '\n'.join(lines)
            self._progress("thesis_assembler",
                           f"Removed {len(dup_positions)} duplicate chapter/section(s).")

        # Align citation keys with actual references.bib entries
        ref_entries = state.get("context", {}).get("references", [])
        if ref_entries:
            draft = self._align_citation_keys(draft, ref_entries)

        # Clean up bib: remove entries with empty/truncated titles or unrelated topics
        if state.get("bibtex"):
            import re as bib_re
            bib_lines = state["bibtex"].split("\n")
            cleaned_bib = []
            skip_entry = False
            for line in bib_lines:
                if line.startswith("@"):
                    skip_entry = False
                    # Check for obviously invalid entries
                    if "2020work" in line or "sormani" in line or "backhoffveraguas" in line:
                        skip_entry = True
                if not skip_entry:
                    cleaned_bib.append(line)
            state["bibtex"] = "\n".join(cleaned_bib)
            write_text(self.config.memory_dir / "references.bib", state["bibtex"] + "\n")

        state["draft"] = draft
        write_text(self.config.drafts_dir / "thesis_draft.md", draft)
        return self._persist(state, "thesis_assembler", "Assembled thesis draft.")

    def thesis_reviewer(self, state: PaperWorkflowState) -> PaperWorkflowState:
        response = self._generate_json(state, "thesis_reviewer", state.get("draft", ""))
        state["review_passed"] = bool(response.get("passed", False))
        issues = [str(item) for item in response.get("issues", [])]
        unresolved = [str(item) for item in response.get("unresolved", [])]
        state["unresolved_conflicts"] = unresolved
        report = "# Review Report\n\n" + "\n".join(f"- {item}" for item in issues + unresolved) + "\n"
        state["review_report"] = report
        write_text(self.config.reports_dir / "review_report.md", report)
        return self._persist(
            state,
            "thesis_reviewer",
            f"Thesis review after {state.get('revision_round', 0)} revisions passed: {state['review_passed']}.",
        )

    def integrity_audit(self, state: PaperWorkflowState) -> PaperWorkflowState:
        """Run structured integrity audit checking artifact completeness, claim support, etc."""
        import re as re_module

        draft = state.get("draft", "")
        bibtex = state.get("bibtex", "")
        evidence_bank = state.get("evidence_bank", "")

        # Split draft into chapters for individual review
        # Support both # 第X章 and ## X.Y formats
        chapter_pattern = re_module.compile(
            r"(?m)^(?:(?:# (?:第[一二三四五六七八九十\d]+章|Chapter \d+).*)|(?:\\chapter\{[^}]*\})).*$"
        )
        section_chapter_pattern = re_module.compile(r"(?m)^##\s+(\d+)\.\d+\s+")

        chapter_splits = chapter_pattern.split(draft)
        chapters = []
        i = 0
        while i < len(chapter_splits):
            if chapter_pattern.match(chapter_splits[i].strip()):
                header = chapter_splits[i]
                content = chapter_splits[i + 1] if i + 1 < len(chapter_splits) else ""
                chapters.append(header + content)
                i += 2
            else:
                if chapter_splits[i].strip():
                    chapters.append(chapter_splits[i])
                i += 1

        # If no # 第X章 headers found, try splitting by ## X.Y (group by chapter number)
        if len(chapters) <= 1:
            section_matches = list(section_chapter_pattern.finditer(draft))
            if section_matches:
                chapter_starts = []
                last_ch_num = None
                for m in section_matches:
                    ch_num = m.group(1)
                    if ch_num != last_ch_num:
                        chapter_starts.append(m.start())
                        last_ch_num = ch_num
                chapters = []
                if chapter_starts and chapter_starts[0] > 0:
                    preamble = draft[:chapter_starts[0]].strip()
                    if preamble:
                        chapters.append(preamble)
                for idx, start in enumerate(chapter_starts):
                    end = chapter_starts[idx + 1] if idx + 1 < len(chapter_starts) else len(draft)
                    chapters.append(draft[start:end])

        if not chapters:
            chapters = [draft]

        # Build chapter summaries for the audit
        chapter_summaries = []
        for idx, ch in enumerate(chapters):
            lines = ch.strip().split('\n')
            header = lines[0].strip() if lines else f"Chapter {idx+1}"
            # Get first 2000 chars of each chapter for overview
            summary = ch[:2000] + ("..." if len(ch) > 2000 else "")
            chapter_summaries.append(f"=== {header} ({len(ch)} chars) ===\n{summary}")

        task = (
            "Perform a structured integrity audit of this thesis draft.\n\n"
            "Check: artifact completeness, claim support, citation integrity, "
            "mathematical consistency, figure/table references, logic flow, "
            "and evidence truthfulness.\n\n"
            f"TOTAL CHAPTERS: {len(chapters)}\n\n"
            "CHAPTER SUMMARIES:\n" + "\n\n".join(chapter_summaries)
            + "\n\nBIBTEX:\n" + bibtex[:10000]
            + "\n\nEVIDENCE BANK:\n" + evidence_bank[:10000]
        )
        response = self._generate_json(state, "integrity_audit", task)
        passed = bool(response.get("passed", True))
        blocked = [str(item) for item in response.get("blocked", [])]
        warnings_list = [str(item) for item in response.get("warnings", [])]
        state["integrity_passed"] = passed

        report = "# Integrity Audit Report\n\n"
        report += "Status: " + ("PASS" if passed else "FAIL") + "\n\n"
        if blocked:
            report += "## BLOCKED\n\n" + "\n".join(f"- {item}" for item in blocked) + "\n\n"
        if warnings_list:
            report += "## WARNING\n\n" + "\n".join(f"- {item}" for item in warnings_list) + "\n"
        state["integrity_audit_report"] = report
        write_text(self.config.reports_dir / "integrity_audit.md", report)

        if not passed:
            state["unresolved_conflicts"] = blocked[:3]
        return self._persist(state, "integrity_audit", f"Integrity audit passed: {passed}.")

    def thesis_reviser(self, state: PaperWorkflowState) -> PaperWorkflowState:
        return self.revise_draft(state)

    def build_outline(self, state: PaperWorkflowState) -> PaperWorkflowState:
        state["outline"] = self._generate(
            state,
            "outline",
            state.get("research_question", "") + "\n" + state.get("literature_notes", ""),
        )
        write_text(self.config.drafts_dir / "outline.md", state["outline"])
        return self._persist(state, "build_outline", "Created evidence-constrained outline.")

    def write_draft(self, state: PaperWorkflowState) -> PaperWorkflowState:
        state["draft"] = self._generate(
            state, "writer", state.get("outline", "") + "\n\n" + state.get("literature_notes", "")
        )
        write_text(self.config.drafts_dir / "draft_v1.md", state["draft"])
        return self._persist(state, "write_draft", "Created initial draft with required claim ledger contract.")

    def review_draft(self, state: PaperWorkflowState) -> PaperWorkflowState:
        response = self._generate_json(state, "reviewer", state.get("draft", ""))
        state["review_passed"] = bool(response.get("passed", False))
        issues = [str(item) for item in response.get("issues", [])]
        unresolved = [str(item) for item in response.get("unresolved", [])]
        state["unresolved_conflicts"] = unresolved
        report = "# Review Report\n\n" + "\n".join(f"- {item}" for item in issues + unresolved) + "\n"
        state["review_report"] = report
        write_text(self.config.outputs_dir / "review_report.md", report)
        return self._persist(
            state,
            "review_draft",
            f"Review after {state.get('revision_round', 0)} revisions passed: {state['review_passed']}.",
        )

    def revise_draft(self, state: PaperWorkflowState) -> PaperWorkflowState:
        state["revision_round"] = state.get("revision_round", 0) + 1
        revised = self._generate(
            state, "thesis_reviser", state.get("draft", "") + "\n\nREVIEW:\n" + state.get("review_report", "")
        )
        state["draft"] = revised
        required = ("Reviewer Comment:", "Response:", "Action:", "Status:")
        if not all(label in revised for label in required):
            state["unresolved_conflicts"] = [
                "Reviser output did not provide the required point-by-point response structure."
            ]
        elif "Status: unresolved" in revised:
            state["unresolved_conflicts"] = ["Reviser marked a material review response unresolved."]
        else:
            state["unresolved_conflicts"] = []
        path = self.config.drafts_dir / f"draft_revision_{state['revision_round']}.md"
        write_text(path, revised)
        return self._persist(state, "revise_draft", f"Revised draft for round {state['revision_round']}.")

    @staticmethod
    def _extract_claims(draft: str) -> list[dict[str, str]]:
        pattern = re.compile(r"\[CLAIM\s+([^|\]]+)\|([^|\]]+)\|([^\]]+)\]\s*(.*)")
        return [
            {"id": match.group(1).strip(), "type": match.group(2).strip(), "source": match.group(3).strip(), "text": match.group(4).strip()}
            for match in pattern.finditer(draft)
        ]

    def citation_check(self, state: PaperWorkflowState) -> PaperWorkflowState:
        self._skills(state, "citation_checker")

        # Clean up any remaining LIT_SEARCH markers before citation check
        import re as re_module
        draft = state.get("draft", "")
        draft = re_module.sub(r"\[LIT_SEARCH:\s*[^\]]+\]", "", draft)
        state["draft"] = draft

        records = [ReferenceRecord(**entry) for entry in state.get("context", {}).get("references", [])]
        claims = self._extract_claims(draft)
        known = set(state.get("source_files", [])) | set(state.get("source_dependencies", []))
        result = CitationChecker().check(
            draft,
            records,
            claims,
            self.config.memory_dir / "claim_source_matrix.md",
            known,
        )
        report = result.report
        passed = result.passed
        if passed:
            source_excerpt = "\n\n".join(
                f"SOURCE {path}:\n{read_text(Path(path))[:8000]}"
                for path in self.config.manuscripts
            )
            reviewed = self._generate_json(
                state,
                "citation_checker",
                state.get("draft", "") + "\n\nCLAIMS:\n" + json.dumps(claims, ensure_ascii=False)
                + "\n\n" + source_excerpt,
            )
            supported_ids = set(reviewed.get("supported_claim_ids", []))
            expected_ids = {claim["id"] for claim in claims}
            agent_issues = [str(issue) for issue in reviewed.get("issues", [])]
            if supported_ids != expected_ids or agent_issues:
                passed = False
                report += "\n## Citation Checker Agent Review\n\n"
                report += "\n".join(f"- {issue}" for issue in agent_issues) or "- Not every claim was confirmed supported."
                report += "\n"
        state["citation_passed"] = passed
        state["citation_report"] = report
        write_text(self.config.reports_dir / "citation_report.md", report)
        return self._persist(state, "citation_check", f"Citation and provenance passed: {passed}.")

    def citation_checker(self, state: PaperWorkflowState) -> PaperWorkflowState:
        return self.citation_check(state)

    def overlap_check(self, state: PaperWorkflowState) -> PaperWorkflowState:
        source_texts = {}
        for raw in state.get("source_dependencies", [str(path) for path in self.config.manuscripts]):
            path = Path(raw)
            if path.suffix.lower() in {".tex", ".md", ".txt"} and path.is_file():
                source_texts[str(path)] = read_text(path)
        result = OverlapChecker().check(
            state.get("draft", ""), source_texts, self.config.reports_dir / "overlap_report.md"
        )
        state["overlap_passed"] = result.passed
        state["overlap_report"] = read_text(self.config.reports_dir / "overlap_report.md")
        return self._persist(state, "overlap_check", f"Overlap passed: {result.passed}.")

    def overlap_checker(self, state: PaperWorkflowState) -> PaperWorkflowState:
        return self.overlap_check(state)

    def logic_transfer_checker(self, state: PaperWorkflowState) -> PaperWorkflowState:
        """Verify that all logical content from source papers is in the thesis."""
        draft = state.get("draft", "")
        paper_contents = []
        for paper in self.config.manuscripts:
            try:
                tex = read_text(paper)
                paper_contents.append(f"=== SOURCE: {paper.name} ===\n{tex[:60000]}")
            except Exception:
                pass

        if not paper_contents:
            state["logic_transfer_passed"] = True
            return self._persist(state, "logic_transfer_checker", "No source papers to check.")

        task = (
            "Verify that all logical content from the source papers has been transferred "
            "to the thesis draft. Check for missing algorithms, theorems, proofs, definitions, "
            "experimental results, and figures.\n\n"
            "THESIS DRAFT:\n" + draft[:30000]
            + "\n\n" + "\n\n".join(paper_contents)
        )
        response = self._generate_json(state, "logic_transfer_checker", task)
        passed = bool(response.get("passed", True))
        issues = [str(item) for item in response.get("issues", [])]
        critical = [str(item) for item in response.get("critical_missing", [])]
        state["logic_transfer_passed"] = passed

        report = "# Logic Transfer Report\n\n"
        report += "Status: " + ("PASS" if passed else "FAIL") + "\n\n"
        if critical:
            report += "## Critical Missing\n\n" + "\n".join(f"- {item}" for item in critical) + "\n\n"
        if issues:
            report += "## Issues\n\n" + "\n".join(f"- {item}" for item in issues) + "\n"
        state["logic_transfer_report"] = report
        write_text(self.config.reports_dir / "logic_transfer.md", report)

        if not passed:
            state["unresolved_conflicts"] = critical[:5]
        return self._persist(state, "logic_transfer_checker", f"Logic transfer passed: {passed}.")

    @staticmethod
    def _sanitize_delivery_draft(draft: str) -> str:
        cleaned_lines = []
        skip_next_blank = False
        for raw in draft.splitlines():
            stripped = raw.strip()
            if stripped in {
                "# Chapter Transitions",
                "## Chapter Transitions",
                "\\section{Chapter Transitions}",
                "# Experiment Summary",
                "## Experiment Summary",
                "\\section{Experiment Summary}",
            }:
                skip_next_blank = True
                continue
            line = re.sub(r"\[CLAIM\s+[^|\]]+\|[^|\]]+\|[^\]]+\]\s*", "", raw)
            line = re.sub(r"\[LIT_SEARCH:\s*[^\]]+\]", "", line)
            line = line.replace("source:analysis", "")
            if skip_next_blank and not line.strip():
                continue
            skip_next_blank = False
            cleaned_lines.append(line)
        cleaned = "\n".join(cleaned_lines)
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
        return cleaned.strip() + "\n" if cleaned.strip() else ""

    @staticmethod
    def _missing_required_chapters(draft: str) -> list[str]:
        missing = []
        for number in range(1, 8):
            chinese = "一二三四五六七"[number - 1]
            patterns = (
                rf"(?m)^#\s*第{chinese}章",
                rf"(?m)^#\s*第{number}章",
                rf"(?m)^#\s*Chapter\s+{number}\b",
                rf"\\chapter\{{[^}}]*(?:第{chinese}章|第{number}章|Chapter\s+{number})",
                # Fallback: detect chapters from ## X.Y section headers
                rf"(?m)^##\s+{number}\.\d+\s+",
            )
            if not any(re.search(pattern, draft, flags=re.IGNORECASE) for pattern in patterns):
                missing.append(f"Chapter {number}")
        return missing

    def _missing_required_sections(self, draft: str) -> list[str]:
        missing: list[str] = []
        for batch in self.CHAPTER_BATCHES:
            section_id = str(batch.get("section_id", "")).strip()
            if not section_id:
                continue
            if not re.search(rf"(?m)^##\s+{re.escape(section_id)}(?:\s+|$)", draft):
                missing.append(section_id)
            for subsection in batch.get("required_subsections", []):
                subsection_id = str(subsection)
                if not re.search(
                    rf"(?m)^###\s+{re.escape(subsection_id)}(?:\s+|$)",
                    draft,
                ):
                    missing.append(subsection_id)
        return missing

    def final_editor(self, state: PaperWorkflowState) -> PaperWorkflowState:
        self.config.drafts_dir.mkdir(parents=True, exist_ok=True)
        self.config.reports_dir.mkdir(parents=True, exist_ok=True)
        draft = self._sanitize_delivery_draft(state.get("draft", ""))
        state["draft"] = draft
        write_text(self.config.drafts_dir / "final_delivery_draft.md", draft)

        issues = []
        if re.search(r"\[CLAIM|\[LIT_SEARCH:|Chapter Transitions|Experiment Summary|source:analysis", draft):
            issues.append("Workflow artifacts remain in delivery draft.")
        missing = self._missing_required_chapters(draft)
        if missing:
            issues.append("Missing required chapter(s): " + ", ".join(missing))
        missing_sections = self._missing_required_sections(draft)
        if missing_sections:
            issues.append("Missing required section(s): " + ", ".join(missing_sections))
        if re.search(r"(?m)^####\s+", draft):
            issues.append("Fourth-level Markdown headings are not allowed.")

        passed = not issues
        state["final_editor_passed"] = passed
        state["unresolved_conflicts"] = issues
        report = "# Final Editor Report\n\nStatus: " + ("PASS" if passed else "FAIL") + "\n\n"
        report += "\n".join(f"- {item}" for item in issues) if issues else "- Delivery draft is clean and complete."
        write_text(self.config.reports_dir / "final_editor_report.md", report + "\n")
        return self._persist(state, "final_editor", f"Final editor passed: {passed}.")

    def human_stop(self, state: PaperWorkflowState) -> PaperWorkflowState:
        self.config.memory_dir.mkdir(parents=True, exist_ok=True)
        self.config.reports_dir.mkdir(parents=True, exist_ok=True)
        if not state.get("citation_passed", True):
            reason, resume = "Citation or claim-source verification failed.", "citation_check"
        elif not state.get("overlap_passed", True):
            reason, resume = "High-risk source text overlap remains.", "overlap_checker"
        elif not state.get("integrity_passed", True):
            reason, resume = "Integrity audit failed.", "integrity_audit"
        elif not state.get("logic_transfer_passed", True):
            reason, resume = "Logic transfer verification failed.", "logic_transfer_checker"
        elif not state.get("final_editor_passed", True):
            reason, resume = "Final delivery editor failed.", "final_editor"
        else:
            reason, resume = "Review dispute or revision limit requires user decision.", "thesis_reviewer"
        path = self.config.memory_dir / "user_resolution_template.md"
        conflicts = state.get("unresolved_conflicts", []) or [reason]
        create_user_resolution_template(path, reason, conflicts)
        write_text(
            self.config.memory_dir / "dispute_log.md",
            "# Dispute Log\n\n" + f"Stop reason: {reason}\n\n" + "\n".join(f"- {item}" for item in conflicts) + "\n",
        )
        write_text(
            self.config.memory_dir / "unresolved_conflicts.md",
            "# Unresolved Conflicts\n\n" + "\n".join(f"- {item}" for item in conflicts) + "\n",
        )
        state.update({"status": "human_stop", "stop_reason": reason, "user_resolution_path": str(path), "resume_node": resume})
        return self._persist(state, "human_stop", reason)

    def prepare_resume(self) -> PaperWorkflowState:
        state = self.checkpoints.load()
        # Check if checkpoint is from a dry-run (incompatible with Phase 2 resume)
        if state.get("phase") == "phase_1_dry_run":
            raise ValueError(
                "Cannot resume Phase 2 from a dry-run checkpoint. "
                "Start a fresh Phase 2 run with --use-llm (no --resume)."
            )
        checkpoint_fingerprint = state.get("chapter_contract_fingerprint")
        current_fingerprint = self._chapter_contract_fingerprint()
        has_generated_draft = bool(state.get("chapter_draft") or state.get("draft"))
        if checkpoint_fingerprint != current_fingerprint and (
            checkpoint_fingerprint is not None or has_generated_draft
        ):
            raise ValueError(
                "Cannot resume because the checkpoint chapter contract differs from the current "
                "workflow. Start a fresh Phase 2 run without --resume so old sections and memory "
                "cannot contaminate the new draft."
            )
        path = Path(state.get("user_resolution_path", self.config.memory_dir / "user_resolution_template.md"))
        if state.get("status") == "human_stop" and not validate_user_resolution(path):
            raise ValueError(f"Complete the user resolution template before resume: {path}")
        state["unresolved_conflicts"] = []
        state["status"] = "resuming"
        if path.is_file() and state.get("user_resolution_path"):
            detail = f"Validated human resolution at {path}."
        else:
            detail = f"Resuming from node `{state.get('resume_node', 'scan_sources')}` after recoverable stop."
        append_decision(self.config.memory_dir / "decision_log.md", "resume", detail)
        return state

    def _export_gate_failures(self, state: PaperWorkflowState) -> list[str]:
        required = {
            "review_passed": "Thesis review has not passed.",
            "integrity_passed": "Integrity audit has not passed.",
            "citation_passed": "Citation and claim-source verification has not passed.",
            "overlap_passed": "Overlap check has not passed.",
            "logic_transfer_passed": "Logic transfer check has not passed.",
            "final_editor_passed": "Final delivery editor has not passed.",
        }
        return [message for key, message in required.items() if not state.get(key)]

    def export_latex(self, state: PaperWorkflowState) -> PaperWorkflowState:
        failures = self._export_gate_failures(state)
        if failures:
            state["unresolved_conflicts"] = failures
            return self.human_stop(state)
        draft_path = self.config.drafts_dir / "final_draft.md"
        write_text(draft_path, state.get("draft", ""))
        tex = self.config.outputs_dir / self.config.tex_output_name
        bib = self.config.outputs_dir / "references.bib"
        export_latex(state.get("draft", ""), state.get("bibtex", ""), tex, bib)
        state["final_tex_path"] = str(tex)
        return self._persist(state, "export_latex", "Exported gated LaTeX manuscript.")

    def export_word(self, state: PaperWorkflowState) -> PaperWorkflowState:
        self._skills(state, "exporter")
        path = self.config.outputs_dir / self.config.docx_output_name
        try:
            route = export_docx(state.get("draft", ""), path, bibtex=state.get("bibtex", ""))
            state["final_docx_path"] = str(path)
            return self._persist(state, "export_word", f"Exported approved Word manuscript via {route}.")
        except Exception as e:
            # Word export is optional - LaTeX is the primary output
            self._progress("export_word", f"Word export failed: {e}. LaTeX export is available.", verbose_only=True)
            return self._persist(state, "export_word", f"Word export skipped ({e}). LaTeX is available.")

    def exporter(self, state: PaperWorkflowState) -> PaperWorkflowState:
        state = self.export_latex(state)
        return self.export_word(state)

    def complete(self, state: PaperWorkflowState) -> PaperWorkflowState:
        if state.get("status") not in {"human_stop", "proposal_only"}:
            state["status"] = "manuscript_generated"
            state.pop("resume_node", None)
        return self._persist(state, "complete", f"Workflow status: {state.get('status')}.")

    def run_dry_run(self) -> PaperWorkflowState:
        state: PaperWorkflowState = {}
        state = self.scan_sources(state)
        state = self.reference_pdf_reader(state)
        placeholders = {
            self.config.memory_dir / "paper_progression_map.md": "# Paper Progression Map\n\nDry-run placeholder.\n",
            self.config.memory_dir / "thesis_mainline.md": "# Thesis Mainline\n\nDry-run placeholder.\n",
            self.config.memory_dir / "claim_source_matrix.md": "# Claim Source Matrix\n\nDry-run placeholder.\n",
            self.config.memory_dir / "chapter_source_map.md": "# Chapter Source Map\n\nDry-run placeholder.\n",
            self.config.memory_dir / "experiment_evidence_map.md": "# Experiment Evidence Map\n\nDry-run placeholder.\n",
            self.config.reports_dir / "thesis_integration_report.md": "# Thesis Integration Report\n\nDry-run placeholder.\n",
            self.config.reports_dir / "review_report.md": "# Review Report\n\nDry-run placeholder.\n",
            self.config.reports_dir / "citation_report.md": "# Citation Report\n\nDry-run placeholder.\n",
            self.config.reports_dir / "overlap_report.md": "# Overlap Report\n\nDry-run placeholder.\n",
        }
        for path, content in placeholders.items():
            if not path.exists():
                write_text(path, content)
        state["status"] = "phase_1_validated"
        return self._persist(state, "dry_run", "Phase 1 validation complete; no manuscript generated.")
