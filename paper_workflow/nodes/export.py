from paper_workflow.state import PaperWorkflowState


def latex(runtime, state: PaperWorkflowState) -> PaperWorkflowState:
    return runtime.export_latex(state)


def word(runtime, state: PaperWorkflowState) -> PaperWorkflowState:
    return runtime.export_word(state)
