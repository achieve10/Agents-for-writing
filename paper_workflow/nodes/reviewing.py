from paper_workflow.state import PaperWorkflowState


def review(runtime, state: PaperWorkflowState) -> PaperWorkflowState:
    return runtime.review_draft(state)


def stop_for_human(runtime, state: PaperWorkflowState) -> PaperWorkflowState:
    return runtime.human_stop(state)
