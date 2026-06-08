from paper_workflow.state import PaperWorkflowState


def write(runtime, state: PaperWorkflowState) -> PaperWorkflowState:
    return runtime.write_draft(state)


def revise(runtime, state: PaperWorkflowState) -> PaperWorkflowState:
    return runtime.revise_draft(state)
