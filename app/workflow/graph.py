import os
from collections.abc import Callable
from datetime import datetime

from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy, interrupt

from app.research.research import answer_question as default_research
from app.sales.fit import (
    DEFAULT_ICP,
    assess_fit as default_assess_fit,
    assess_fit_with_llm,
)
from app.sales.outreach import draft_outreach as default_draft_outreach
from app.storage.approval_store import record_decision as default_record_decision
from app.storage.draft_store import save_draft as default_save_draft
from app.storage.icp_store import get_icp as default_get_icp
from app.storage.lead_store import get_lead_from_db as default_get_lead
from app.storage.outbox_store import (
    get_outbox_message as default_get_outbox_message,
    queue_message as default_queue_message,
)
from app.workflow.state import WorkflowState


def _json_safe(row: dict) -> dict:
    return {
        key: value.isoformat() if isinstance(value, datetime) else value
        for key, value in row.items()
    }


def build_graph(
    *,
    checkpointer,
    get_lead: Callable[[str], dict | None] = default_get_lead,
    research: Callable[[str, str], str] = default_research,
    get_icp: Callable[[], dict] = lambda: dict(DEFAULT_ICP),
    assess_fit: Callable[..., dict] = default_assess_fit,
    qualify_lead: Callable[..., dict] | None = None,
    draft_outreach: Callable[..., dict] = default_draft_outreach,
    save_draft: Callable[[dict], dict] = default_save_draft,
    record_decision: Callable[[str, str], dict] = default_record_decision,
    get_outbox_message: Callable[[str], dict | None] = default_get_outbox_message,
    queue_message: Callable[[str], dict] = default_queue_message,
):
    def lookup_node(state: WorkflowState) -> dict:
        lead = get_lead(state["lead_id"])
        if lead is None:
            return {
                "lead": None,
                "status": "not_found",
                "error": f"Unknown lead ID: {state['lead_id']}",
            }
        return {"lead": lead, "status": "loaded"}

    def research_node(state: WorkflowState) -> dict:
        lead = state["lead"]
        summary = research(lead["company"], state["question"])
        return {"research_summary": summary, "status": "researched"}

    def qualify_node(state: WorkflowState) -> dict:
        icp = get_icp()
        research_summary = state.get("research_summary")
        if qualify_lead is not None:
            fit = qualify_lead(state["lead"], icp, research_summary)
        elif (
            assess_fit is default_assess_fit
            and research_summary
            and (icp.get("description") or "").strip()
            and os.getenv("GROQ_API_KEY")
        ):
            fit = assess_fit_with_llm(state["lead"], icp, research_summary)
        else:
            fit = assess_fit(state["lead"], icp)
        return {"fit": fit, "status": fit["status"]}

    def draft_node(state: WorkflowState) -> dict:
        icp = get_icp()
        try:
            draft_payload = draft_outreach(
                state["lead"],
                icp,
                research_summary=state.get("research_summary"),
                fit=state.get("fit"),
            )
        except TypeError:
            draft_payload = draft_outreach(state["lead"], icp)
        if state.get("fit") is not None and "fit" not in draft_payload:
            draft_payload["fit"] = state.get("fit")
        saved = _json_safe(save_draft(draft_payload))
        return {"draft": saved, "status": "awaiting_approval"}

    def approval_node(state: WorkflowState) -> dict:
        draft = state["draft"]
        response = interrupt(
            {
                "draft_id": draft["id"],
                "to": draft["to"],
                "subject": draft["subject"],
                "body": draft["body"],
                "prompt": "Type APPROVE to queue this message: ",
            }
        )
        decision = "approved" if response == "APPROVE" else "rejected"
        record_decision(draft["id"], decision)
        return {"decision": decision, "status": decision}

    def deliver_node(state: WorkflowState) -> dict:
        draft_id = state["draft"]["id"]
        existing = get_outbox_message(draft_id)
        if existing is not None:
            return {
                "queued_message": _json_safe(existing),
                "status": "already_queued",
            }
        queued = _json_safe(queue_message(draft_id))
        return {"queued_message": queued, "status": "queued"}

    def after_lookup(state: WorkflowState) -> str:
        if state["status"] != "loaded":
            return END
        return "research" if state.get("question") else "qualify"

    def after_qualify(state: WorkflowState) -> str:
        return "draft" if state["status"] == "fit" else END

    def after_approval(state: WorkflowState) -> str:
        return "deliver" if state["decision"] == "approved" else END

    graph = StateGraph(WorkflowState)
    graph.add_node("lookup", lookup_node)
    graph.add_node(
        "research",
        research_node,
        retry_policy=RetryPolicy(max_attempts=2),
    )
    graph.add_node("qualify", qualify_node)
    graph.add_node("draft", draft_node)
    graph.add_node("approval", approval_node)
    graph.add_node("deliver", deliver_node)

    graph.add_edge(START, "lookup")
    graph.add_conditional_edges(
        "lookup",
        after_lookup,
        {"research": "research", "qualify": "qualify", END: END},
    )
    graph.add_edge("research", "qualify")
    graph.add_conditional_edges("qualify", after_qualify, {"draft": "draft", END: END})
    graph.add_edge("draft", "approval")
    graph.add_conditional_edges("approval", after_approval, {"deliver": "deliver", END: END})
    graph.add_edge("deliver", END)

    return graph.compile(checkpointer=checkpointer)
