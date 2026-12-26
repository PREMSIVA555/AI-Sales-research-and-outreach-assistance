import os
import sys
from uuid import uuid4

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command
from psycopg.conninfo import make_conninfo

from app.storage.icp_store import get_icp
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


def print_result(thread_id: str, result: dict) -> None:
    print(f"Thread ID: {thread_id}")

    if "__interrupt__" in result:
        payload = result["__interrupt__"][0].value
        print(f"Status: awaiting_approval (draft {payload['draft_id']})")
        print(f"\nTo: {payload['to']}")
        print(f"Subject: {payload['subject']}\n")
        print(payload["body"])
        print(
            f'\nResume later with:\n'
            f'uv run --env-file .env python -m app.workflow.run resume {thread_id} APPROVE'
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
            thread_id = uuid4().hex[:12]
            config = {"configurable": {"thread_id": thread_id}}
            result = graph.invoke({"lead_id": sys.argv[2]}, config)
            print_result(thread_id, result)
        elif action == "resume" and len(sys.argv) == 4:
            thread_id = sys.argv[2]
            config = {"configurable": {"thread_id": thread_id}}
            result = graph.invoke(Command(resume=sys.argv[3]), config)
            print_result(thread_id, result)
        else:
            raise SystemExit("Invalid arguments. Use 'start <lead-id>' or 'resume <thread-id> <decision>'.")


if __name__ == "__main__":
    main()