from typing import TypedDict


class WorkflowState(TypedDict, total=False):

    question: str | None
    lead_id: str
    lead: dict | None
    research_summary: str | None
    fit: dict | None
    draft: dict | None
    decision: str | None
    queued_message: dict | None
    status: str
    error: str | None