from paper_workflow.state import PaperWorkflowState


def run(runtime, state: PaperWorkflowState) -> PaperWorkflowState:
    return runtime.build_outline(state)
