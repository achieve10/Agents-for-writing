from __future__ import annotations

from typing import Any, TypedDict


class PaperWorkflowState(TypedDict, total=False):
    run_id: str
    phase: str
    status: str
    project_root: str
    project_mode: str
    source_files: list[str]
    source_dependencies: list[str]
    reference_pdfs: list[str]
    source_manifest_path: str
    skill_records: list[dict[str, str]]
    paper1_summary: str
    paper2_summary: str
    experiment_evidence: str
    research_question: str
    novelty_claims: list[str]
    novelty_passed: bool
    source_notes: str
    reference_pdf_notes: str
    paper_progression_map: str
    thesis_mainline: str
    thesis_integration_passed: bool
    chapter_source_map: str
    chapter_draft: str
    chapter_generation_memory: str
    chapter_contract_fingerprint: str
    section_review_reports: list[dict[str, Any]]
    section_style_reports: list[dict[str, Any]]
    approved_original_sections: dict[str, str]
    section_polish_status: dict[str, str]
    experiment_summary: str
    literature_notes: str
    bibtex: str
    outline: str
    draft: str
    review_report: str
    revision_report: str
    citation_report: str
    claim_source_matrix: str
    overlap_report: str
    disputes: list[str]
    unresolved_conflicts: list[str]
    revision_round: int
    max_revision_rounds: int
    review_passed: bool
    integrity_passed: bool
    citation_passed: bool
    overlap_passed: bool
    logic_transfer_passed: bool
    final_editor_passed: bool
    stop_reason: str
    user_resolution_path: str
    final_docx_path: str
    final_tex_path: str
    resume_node: str
    context: dict[str, Any]

    # PaperSpine additions
    scene_analysis: str
    style_profile: str
    evidence_bank: str
    citation_support_bank: str
    writing_rationale_matrix: str
    section_blueprints: str
    figure_asset_map: str
    claim_register: str
    logic_transfer_report: str
    integrity_audit_report: str
    motivation_confirmed: bool
    confirmed_motivation: str
