from paper_workflow.state import PaperWorkflowState


def run(runtime, state: PaperWorkflowState) -> PaperWorkflowState:
    return runtime.read_sources(state)
