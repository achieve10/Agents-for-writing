from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def _path(value: str) -> Path:
    return Path(value).expanduser().resolve()


@dataclass(frozen=True)
class WorkflowConfig:
    input_root: Path
    workspace_root: Path
    project_mode: str
    manuscripts: tuple[Path, ...]
    simulation_directories: tuple[Path, ...]
    simulation_files: tuple[Path, ...]
    reference_roots: tuple[Path, ...]
    memory_dir: Path
    drafts_dir: Path
    outputs_dir: Path
    reports_dir: Path
    checkpoint_path: Path
    additional_context: tuple[Path, ...] = ()
    tex_output_name: str = "thesis_draft.tex"
    docx_output_name: str = "thesis_draft.docx"
    required_prompts: tuple[str, ...] = ()
    skill_roots: tuple[Path, ...] = ()
    agent_categories: dict[str, tuple[str, ...]] = field(default_factory=dict)
    literature_providers: tuple[str, ...] = ("crossref", "arxiv")
    literature_queries: tuple[str, ...] = ()
    literature_topics: tuple[str, ...] = ()
    forbidden_terms: tuple[str, ...] = ()
    max_revision_rounds: int = 3
    allow_missing_figures: bool = True
    latex_allowed_roots: tuple[Path, ...] = ()
    require_distinct_writer_reviewer: bool = True
    require_new_research_contribution: bool = False
    require_new_experiment: bool = False
    forbid_fabricated_results: bool = True
    forbid_fabricated_citations: bool = True
    forbid_large_text_reuse: bool = True

    @classmethod
    def from_mapping(cls, data: dict[str, Any]) -> "WorkflowConfig":
        inputs = data.get("input", {})
        workspace = data.get("workspace", {})
        outputs = data.get("outputs", {})
        skills = data.get("skills", {})
        dependency = data.get("latex_dependencies", {})
        workflow = data.get("workflow", {})
        return cls(
            input_root=_path(data["input_root"]),
            workspace_root=_path(data["workspace_root"]),
            project_mode=str(data.get("project", {}).get("mode", "thesis_synthesis")),
            manuscripts=tuple(_path(item) for item in inputs.get("manuscripts", [])),
            simulation_directories=tuple(
                _path(item) for item in inputs.get("simulation_directories", [])
            ),
            simulation_files=tuple(_path(item) for item in inputs.get("simulation_files", [])),
            reference_roots=tuple(_path(item) for item in inputs.get("reference_roots", [])),
            memory_dir=_path(workspace["memory"]),
            drafts_dir=_path(workspace["drafts"]),
            outputs_dir=_path(workspace["outputs"]),
            reports_dir=_path(workspace.get("reports", str(_path(workspace["outputs"]).parent / "reports"))),
            checkpoint_path=_path(workspace["checkpoint"]),
            additional_context=tuple(_path(item) for item in inputs.get("additional_context", [])),
            tex_output_name=str(outputs.get("tex", "thesis_draft.tex")),
            docx_output_name=str(outputs.get("docx", "thesis_draft.docx")),
            required_prompts=tuple(data.get("prompts", {}).get("required", [])),
            skill_roots=tuple(_path(item) for item in skills.get("roots", [])),
            agent_categories={
                name: tuple(categories)
                for name, categories in skills.get("agent_categories", {}).items()
            },
            literature_providers=tuple(
                data.get("literature", {}).get("providers", ["crossref", "arxiv"])
            ),
            literature_queries=tuple(data.get("literature", {}).get("queries", [])),
            literature_topics=tuple(data.get("literature", {}).get("topics", [])),
            forbidden_terms=tuple(workflow.get("forbidden_terms", [])),
            max_revision_rounds=int(workflow.get("max_revision_rounds", 3)),
            allow_missing_figures=bool(dependency.get("allow_missing_figures", True)),
            latex_allowed_roots=tuple(_path(item) for item in dependency.get("allowed_roots", [])),
            require_distinct_writer_reviewer=bool(
                workflow.get("require_distinct_writer_reviewer", True)
            ),
            require_new_research_contribution=bool(workflow.get("require_new_research_contribution", False)),
            require_new_experiment=bool(workflow.get("require_new_experiment", False)),
            forbid_fabricated_results=bool(workflow.get("forbid_fabricated_results", True)),
            forbid_fabricated_citations=bool(workflow.get("forbid_fabricated_citations", True)),
            forbid_large_text_reuse=bool(workflow.get("forbid_large_text_reuse", True)),
        )

    @classmethod
    def load(cls, path: Path) -> "WorkflowConfig":
        try:
            import yaml
        except ImportError as exc:
            raise RuntimeError("PyYAML is required to load config.yaml") from exc
        with path.open("r", encoding="utf-8") as handle:
            mapping = yaml.safe_load(handle)
        return cls.from_mapping(mapping)

    @property
    def writable_paths(self) -> tuple[Path, ...]:
        return (self.memory_dir, self.drafts_dir, self.outputs_dir, self.reports_dir, self.checkpoint_path)

    @property
    def input_paths(self) -> tuple[Path, ...]:
        return self.manuscripts + self.simulation_directories + self.simulation_files + self.reference_roots

    def validate(self) -> None:
        from .io import ensure_under

        if self.input_root == self.workspace_root:
            raise ValueError("input_root and workspace_root must be distinct")
        ensure_under(self.workspace_root, self.input_root)
        for source in self.input_paths:
            ensure_under(source, self.input_root)
            try:
                ensure_under(source, self.workspace_root)
            except ValueError:
                pass
            else:
                raise ValueError(f"Source path is inside writable workspace_root: {source}")
        if len(self.manuscripts) != 2:
            raise ValueError("Exactly two source manuscripts are required")
        for output in self.writable_paths:
            try:
                ensure_under(output, self.workspace_root)
            except ValueError as exc:
                raise ValueError(f"Writable path outside workspace_root: {output}") from exc
        if self.max_revision_rounds < 1:
            raise ValueError("max_revision_rounds must be positive")
        for root in self.latex_allowed_roots:
            ensure_under(root, self.input_root)
            try:
                ensure_under(root, self.workspace_root)
            except ValueError:
                continue
            raise ValueError(f"LaTeX dependency root is inside writable workspace_root: {root}")
        for name in (self.tex_output_name, self.docx_output_name):
            if Path(name).name != name:
                raise ValueError(f"Output file name must not include directories: {name}")
