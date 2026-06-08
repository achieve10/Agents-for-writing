from __future__ import annotations

from typing import Any
import warnings

with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    from langgraph.graph import END, START, StateGraph

from .state import PaperWorkflowState


WORKFLOW_NODES = (
    "entry",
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
    "proof_writer",
    "proof_verifier",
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
    "human_stop",
    "exporter",
    "complete",
)


def route_after_integration(state: PaperWorkflowState) -> str:
    return "outline_agent" if state.get("thesis_integration_passed") else "human_stop"


def route_after_thesis_review(state: PaperWorkflowState) -> str:
    if state.get("review_passed"):
        return "integrity_audit"
    max_rounds = int(state.get("max_revision_rounds", 3))
    if state.get("unresolved_conflicts") or state.get("revision_round", 0) >= max_rounds:
        return "human_stop"
    return "thesis_reviser"


def route_after_citations(state: PaperWorkflowState) -> str:
    # Citation check must pass before proceeding
    if state.get("citation_passed"):
        return "overlap_checker"
    # If citation failed, go back to chapter_writer for fix
    return "human_stop"


def route_after_overlap(state: PaperWorkflowState) -> str:
    return "logic_transfer_checker" if state.get("overlap_passed") else "human_stop"


def route_after_logic_transfer(state: PaperWorkflowState) -> str:
    return "final_editor" if state.get("logic_transfer_passed") else "human_stop"


def route_after_integrity(state: PaperWorkflowState) -> str:
    return "citation_checker" if state.get("integrity_passed") else "human_stop"


def route_after_final_editor(state: PaperWorkflowState) -> str:
    return "exporter" if state.get("final_editor_passed") else "human_stop"


def route_after_thesis_revision(state: PaperWorkflowState) -> str:
    return "human_stop" if state.get("unresolved_conflicts") else "thesis_reviewer"


def _call(runtime: Any, name: str, state: PaperWorkflowState) -> PaperWorkflowState:
    if runtime is None:
        return state
    return getattr(runtime, name)(state)


def create_graph(runtime: Any):
    graph = StateGraph(PaperWorkflowState)
    for name in WORKFLOW_NODES:
        graph.add_node(name, lambda state, current=name: _call(runtime, current, state))
    graph.add_edge(START, "entry")
    graph.add_conditional_edges(
        "entry",
        lambda state: state.get("resume_node", "scan_sources"),
        {name: name for name in WORKFLOW_NODES if name != "entry"},
    )
    # Phase 1: Information gathering
    graph.add_edge("scan_sources", "source_reader")
    graph.add_edge("source_reader", "reference_pdf_reader")
    graph.add_edge("reference_pdf_reader", "scene_analyst")
    graph.add_edge("scene_analyst", "progression_mapper")
    graph.add_edge("progression_mapper", "thesis_mainline_builder")
    graph.add_edge("thesis_mainline_builder", "literature_agent")
    graph.add_edge("literature_agent", "citation_bank_builder")
    graph.add_edge("citation_bank_builder", "claim_source_builder")
    graph.add_edge("claim_source_builder", "thesis_integration_gate")
    graph.add_conditional_edges(
        "thesis_integration_gate",
        route_after_integration,
        {"outline_agent": "outline_agent", "human_stop": "human_stop"},
    )
    # Phase 2: Planning
    graph.add_edge("outline_agent", "blueprint_agent")
    graph.add_edge("blueprint_agent", "human_confirm")
    graph.add_edge("human_confirm", "chapter_writer")
    # Phase 3: Writing with dynamic literature search
    graph.add_edge("chapter_writer", "proof_writer")
    graph.add_edge("proof_writer", "proof_verifier")
    graph.add_edge("proof_verifier", "transition_writer")
    graph.add_edge("transition_writer", "experiment_summarizer")
    graph.add_edge("experiment_summarizer", "evidence_bank_builder")
    graph.add_edge("evidence_bank_builder", "thesis_assembler")
    graph.add_edge("thesis_assembler", "thesis_reviewer")
    # Phase 4: Review-revise loop
    graph.add_conditional_edges(
        "thesis_reviewer",
        route_after_thesis_review,
        {
            "integrity_audit": "integrity_audit",
            "human_stop": "human_stop",
            "thesis_reviser": "thesis_reviser",
        },
    )
    graph.add_conditional_edges(
        "thesis_reviser",
        route_after_thesis_revision,
        {"thesis_reviewer": "thesis_reviewer", "human_stop": "human_stop"},
    )
    # Phase 5: Quality gates
    graph.add_conditional_edges(
        "integrity_audit",
        route_after_integrity,
        {
            "citation_checker": "citation_checker",
            "human_stop": "human_stop",
            "thesis_reviser": "thesis_reviser",
        },
    )
    graph.add_conditional_edges(
        "citation_checker",
        route_after_citations,
        {"overlap_checker": "overlap_checker", "human_stop": "human_stop"},
    )
    graph.add_conditional_edges(
        "overlap_checker",
        route_after_overlap,
        {
            "logic_transfer_checker": "logic_transfer_checker",
            "human_stop": "human_stop",
            "thesis_reviser": "thesis_reviser",
        },
    )
    graph.add_conditional_edges(
        "logic_transfer_checker",
        route_after_logic_transfer,
        {
            "final_editor": "final_editor",
            "human_stop": "human_stop",
            "chapter_writer": "chapter_writer",
        },
    )
    graph.add_conditional_edges(
        "final_editor",
        route_after_final_editor,
        {"exporter": "exporter", "human_stop": "human_stop"},
    )
    # Phase 6: Export
    graph.add_edge("human_stop", "complete")
    graph.add_edge("exporter", "complete")
    graph.add_edge("complete", END)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return graph.compile()
