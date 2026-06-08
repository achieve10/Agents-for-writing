from paper_workflow.state import PaperWorkflowState


def run(runtime, state: PaperWorkflowState) -> PaperWorkflowState:
    return runtime.search_literature(state)
