import os
import sys
from uuid import uuid4

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command
from psycopg.conninfo import make_conninfo

from app.storage.activity_store import safe_record_activity
from app.storage.icp_store import get_icp
from app.storage.run_store import safe_upsert_workflow_run
from app.workflow.graph import build_graph


def get_conninfo() -> str:
    password = os.getenv("POSTGRES_PASSWORD")
    if not password:
        raise SystemExit("Set POSTGRES_PASSWORD before running the workflow.")
    return make_conninfo(
        host=os.getenv("POSTGRES_HOST", "127.0.0.1"),
        port=int(os.getenv("POSTGRES_PORT", "5433")),
        dbname="sales_agent",
        user="sales_agent",
        password=password,
    )


def record_workflow_result(
    thread_id: str,
    lead_id: str | None,
    result: dict,
    *,
    question: str | None = None,
    source: str = "api",
) -> None:
    effective_lead_id = lead_id or (result.get("lead") or {}).get("id")
    if "__interrupt__" in result:
        payload = result["__interrupt__"][0].value
        draft_id = payload.get("draft_id")
        if effective_lead_id:
            safe_upsert_workflow_run(
                thread_id,
                effective_lead_id,
                "awaiting_approval",
                draft_id=draft_id,
                question=question,
                research_summary=result.get("research_summary"),
                fit=result.get("fit"),
                error=None,
            )
        safe_record_activity(
            "run_paused",
            f"Run paused for human approval (thread {thread_id}).",
            thread_id=thread_id,
            draft_id=draft_id,
            lead_id=effective_lead_id,
            details={"source": source, "status": "awaiting_approval"},
        )
        return

    status = result.get("status") or "completed"
    error = result.get("error")
    draft_id = (result.get("draft") or {}).get("id") or (
        result.get("queued_message") or {}
    ).get("draft_id")

    if effective_lead_id:
        safe_upsert_workflow_run(
            thread_id,
            effective_lead_id,
            status,
            draft_id=draft_id,
            question=question,
            research_summary=result.get("research_summary"),
            fit=result.get("fit"),
            error=error,
        )

    event_type = "run_failed" if status in {"failed", "not_found"} else "run_completed"
    level = "error" if event_type == "run_failed" else "info"
    message = (
        f"Run ended with status '{status}': {error}"
        if error
        else f"Run ended with status '{status}'."
    )
    safe_record_activity(
        event_type,
        message,
        level=level,
        thread_id=thread_id,
        draft_id=draft_id,
        lead_id=effective_lead_id,
        details={"source": source, "status": status},
    )


def print_result(thread_id: str, result: dict) -> None:
    print(f"Thread ID: {thread_id}")

    if "__interrupt__" in result:
        payload = result["__interrupt__"][0].value
        print(f"Status: awaiting_approval (draft {payload['draft_id']})")
        print(f"\nTo: {payload['to']}")
        print(f"Subject: {payload['subject']}\n")
        print(payload["body"])
        print(
            f"\nResume later with:\n"
            f"uv run --env-file .env python -m app.workflow.run resume {thread_id} APPROVE"
        )
        return

    print(f"Status: {result.get('status')}")
    if result.get("error"):
        print(f"Error: {result['error']}")
    if result.get("queued_message"):
        msg = result["queued_message"]
        print(f"Queued draft: {msg['draft_id']} (status: {msg['status']})")


def main() -> None:
    if len(sys.argv) < 3:
        raise SystemExit(
            "Usage:\n"
            "  python -m app.workflow.run start <lead-id>\n"
            "  python -m app.workflow.run resume <thread-id> <decision>"
        )

    action = sys.argv[1]
    conninfo = get_conninfo()

    with PostgresSaver.from_conn_string(conninfo) as checkpointer:
        checkpointer.setup()
        graph = build_graph(checkpointer=checkpointer, get_icp=get_icp)

        if action == "start" and len(sys.argv) == 3:
            lead_id = sys.argv[2]
            thread_id = uuid4().hex[:12]
            config = {"configurable": {"thread_id": thread_id}}
            safe_upsert_workflow_run(thread_id, lead_id, "running")
            safe_record_activity(
                "run_started",
                f"Started CLI workflow run for lead {lead_id}.",
                thread_id=thread_id,
                lead_id=lead_id,
                details={"source": "cli"},
            )
            try:
                result = graph.invoke({"lead_id": lead_id}, config)
            except Exception as error:
                safe_upsert_workflow_run(
                    thread_id,
                    lead_id,
                    "failed",
                    error=f"{type(error).__name__}: {error}",
                )
                safe_record_activity(
                    "run_failed",
                    f"CLI run failed for lead {lead_id}: {type(error).__name__}",
                    level="error",
                    thread_id=thread_id,
                    lead_id=lead_id,
                    details={"source": "cli", "error": str(error)},
                )
                raise
            record_workflow_result(thread_id, lead_id, result, source="cli")
            print_result(thread_id, result)
        elif action == "resume" and len(sys.argv) == 4:
            thread_id = sys.argv[2]
            decision = sys.argv[3]
            config = {"configurable": {"thread_id": thread_id}}
            result = graph.invoke(Command(resume=decision), config)
            record_workflow_result(thread_id, None, result, source="cli")
            print_result(thread_id, result)
        else:
            raise SystemExit(
                "Invalid arguments. Use 'start <lead-id>' or 'resume <thread-id> <decision>'."
            )


if __name__ == "__main__":
    main()
