import os
import secrets
import time
from collections import deque
from collections.abc import Callable
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command
from pydantic import BaseModel, Field

from app.storage.db import connect_db
from app.storage.outbox_store import list_outbox_messages
from app.workflow.graph import build_graph
from app.workflow.run import get_conninfo


class StartWorkflowRequest(BaseModel):
    lead_id: str = Field(min_length=1)
    question: str | None = None


class ResumeWorkflowRequest(BaseModel):
    decision: str


def default_check_db() -> bool:
    try:
        with connect_db() as connection:
            connection.execute("SELECT 1")
        return True
    except Exception:
        return False


def _format_result(thread_id: str, result: dict) -> dict:
    if "__interrupt__" in result:
        return {
            "thread_id": thread_id,
            "status": "awaiting_approval",
            "approval": result["__interrupt__"][0].value,
        }
    return {
        "thread_id": thread_id,
        "status": result.get("status"),
        "error": result.get("error"),
        "queued_message": result.get("queued_message"),
    }


def default_start_workflow(lead_id: str, question: str | None = None) -> dict:
    thread_id = uuid4().hex[:12]
    config = {"configurable": {"thread_id": thread_id}}
    payload = {"lead_id": lead_id}
    if question:
        payload["question"] = question

    with PostgresSaver.from_conn_string(get_conninfo()) as checkpointer:
        checkpointer.setup()
        graph = build_graph(checkpointer=checkpointer)
        result = graph.invoke(payload, config)

    return _format_result(thread_id, result)


def default_resume_workflow(thread_id: str, decision: str) -> dict:
    config = {"configurable": {"thread_id": thread_id}}
    with PostgresSaver.from_conn_string(get_conninfo()) as checkpointer:
        checkpointer.setup()
        graph = build_graph(checkpointer=checkpointer)
        result = graph.invoke(Command(resume=decision), config)

    return _format_result(thread_id, result)


def create_app(
    *,
    check_db: Callable[[], bool] = default_check_db,
    list_outbox: Callable[[], list[dict]] = list_outbox_messages,
    start_workflow: Callable[[str, str | None], dict] = default_start_workflow,
    resume_workflow: Callable[[str, str], dict] = default_resume_workflow,
    rate_limit_per_minute: int = 30,
) -> FastAPI:
    api = FastAPI(title="AI Sales Research & Outreach Assistant", version="0.1.0")
    requests_by_client: dict[str, deque[float]] = {}

    def require_owner(authorization: str | None = Header(default=None)) -> str:
        expected = os.getenv("OWNER_API_KEY")
        if not expected:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="OWNER_API_KEY is not configured.",
            )

        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing Bearer token.",
            )

        token = authorization.removeprefix("Bearer ").strip()
        if not secrets.compare_digest(token, expected):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token.",
            )
        return "owner"

    def check_rate_limit(request: Request) -> None:
        client = request.client.host if request.client else "unknown"
        now = time.monotonic()
        window = requests_by_client.setdefault(client, deque())

        while window and now - window[0] >= 60.0:
            window.popleft()

        if len(window) >= rate_limit_per_minute:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded. Try again shortly.",
            )
        window.append(now)

    @api.get("/health")
    def health() -> dict:
        db_ok = check_db()
        if not db_ok:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Database unavailable.",
            )
        return {"status": "ok", "database": "ok"}

    @api.post(
        "/workflows/start",
        dependencies=[Depends(require_owner), Depends(check_rate_limit)],
    )
    def workflow_start(body: StartWorkflowRequest) -> dict:
        return start_workflow(body.lead_id, body.question)

    @api.post(
        "/workflows/{thread_id}/resume",
        dependencies=[Depends(require_owner), Depends(check_rate_limit)],
    )
    def workflow_resume(thread_id: str, body: ResumeWorkflowRequest) -> dict:
        return resume_workflow(thread_id, body.decision)

    @api.get(
        "/outbox",
        dependencies=[Depends(require_owner), Depends(check_rate_limit)],
    )
    def outbox() -> dict:
        return {"messages": list_outbox()}

    return api


app = create_app()