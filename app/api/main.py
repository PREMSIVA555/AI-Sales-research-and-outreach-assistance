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

from app.delivery.mcp_mailer import deliver_queued_message as default_deliver_message
from app.storage.db import connect_db
from app.storage.outbox_store import list_outbox_messages
from app.workflow.graph import build_graph
from app.workflow.run import get_conninfo

from pathlib import Path
from fastapi.responses import FileResponse

from app.storage.draft_store import list_draft_runs, update_draft
from app.storage.icp_store import get_icp as default_get_icp, save_icp as default_save_icp
from app.storage.lead_set_store import (
    create_lead_set as default_create_lead_set,
    get_lead_set as default_get_lead_set,
    list_lead_sets as default_list_lead_sets,
)
from app.storage.lead_store import (
    add_lead_to_db,
    add_leads_bulk as default_add_leads_bulk,
    list_leads_from_db,
)


class StartWorkflowRequest(BaseModel):
    lead_id: str = Field(min_length=1)
    question: str | None = None


class ResumeWorkflowRequest(BaseModel):
    decision: str


class CreateLeadRequest(BaseModel):
    id: str = Field(min_length=1)
    company: str = Field(min_length=1)
    website: str | None = None
    contact_name: str | None = None
    contact_email: str | None = None
    industry: str | None = None
    employee_count: int | None = Field(default=None, ge=0)


class BulkLeadsRequest(BaseModel):
    leads: list[CreateLeadRequest] = Field(min_length=1, max_length=500)


class UpdateDraftRequest(BaseModel):
    subject: str = Field(min_length=1)
    body: str = Field(min_length=1)


class UpdateIcpRequest(BaseModel):
    industry: str = Field(min_length=1)
    min_employees: int = Field(ge=0)
    max_employees: int = Field(ge=0)


class CreateLeadSetRequest(BaseModel):
    name: str = Field(min_length=1)
    lead_ids: list[str] = Field(min_length=1)


class RunLeadSetRequest(BaseModel):
    question: str | None = None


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
            "research_summary": result.get("research_summary"),
            "fit": result.get("fit"),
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
        graph = build_graph(checkpointer=checkpointer, get_icp=default_get_icp)
        result = graph.invoke(payload, config)

    return _format_result(thread_id, result)


def default_resume_workflow(thread_id: str, decision: str) -> dict:
    config = {"configurable": {"thread_id": thread_id}}
    with PostgresSaver.from_conn_string(get_conninfo()) as checkpointer:
        checkpointer.setup()
        graph = build_graph(checkpointer=checkpointer, get_icp=default_get_icp)
        result = graph.invoke(Command(resume=decision), config)

    return _format_result(thread_id, result)


def create_app(
    *,
    check_db: Callable[[], bool] = default_check_db,
    list_outbox: Callable[[], list[dict]] = list_outbox_messages,
    deliver_message: Callable[[str], dict] = default_deliver_message,
    list_leads: Callable[[], list[dict]] = list_leads_from_db,
    add_lead: Callable[[dict], dict] = add_lead_to_db,
    bulk_add_leads: Callable[[list[dict]], dict] = default_add_leads_bulk,
    edit_draft: Callable[[str, str, str], dict | None] = update_draft,
    list_runs: Callable[[], list[dict]] = list_draft_runs,
    get_icp: Callable[[], dict] = default_get_icp,
    save_icp: Callable[[str, int, int], dict] = default_save_icp,
    list_lead_sets: Callable[[], list[dict]] = default_list_lead_sets,
    create_lead_set: Callable[[str, list[str]], dict] = default_create_lead_set,
    get_lead_set: Callable[[str], dict | None] = default_get_lead_set,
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

    @api.post(
        "/outbox/{draft_id}/send",
        dependencies=[Depends(require_owner), Depends(check_rate_limit)],
    )
    def outbox_send(draft_id: str) -> dict:
        try:
            result = deliver_message(draft_id)
        except ValueError as error:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=str(error),
            ) from None
        if result.get("status") == "failed":
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=result.get("error", "MCP email delivery failed."),
            )
        return result



    web_index = Path(__file__).resolve().parents[1] / "web" / "index.html"

    @api.get("/")
    def dashboard() -> FileResponse:
        if not web_index.exists():
            raise HTTPException(status_code=404, detail="Dashboard UI not found.")
        return FileResponse(web_index)

    @api.get(
        "/leads",
        dependencies=[Depends(require_owner), Depends(check_rate_limit)],
    )
    def leads_list() -> dict:
        return {"leads": list_leads()}

    @api.post(
        "/leads",
        status_code=status.HTTP_201_CREATED,
        dependencies=[Depends(require_owner), Depends(check_rate_limit)],
    )
    def leads_create(body: CreateLeadRequest) -> dict:
        try:
            return {"lead": add_lead(body.model_dump())}
        except Exception as error:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Could not create lead: {type(error).__name__}",
            ) from None

    @api.post(
        "/leads/bulk",
        dependencies=[Depends(require_owner), Depends(check_rate_limit)],
    )
    def leads_bulk_create(body: BulkLeadsRequest) -> dict:
        try:
            payload = [item.model_dump() for item in body.leads]
            return bulk_add_leads(payload)
        except Exception as error:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Could not import leads: {type(error).__name__}",
            ) from None

    @api.patch(
        "/drafts/{draft_id}",
        dependencies=[Depends(require_owner), Depends(check_rate_limit)],
    )
    def draft_edit(draft_id: str, body: UpdateDraftRequest) -> dict:
        updated = edit_draft(draft_id, body.subject, body.body)
        if updated is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Draft not found or already reviewed.",
            )
        return {"draft": updated}

    @api.get(
        "/runs",
        dependencies=[Depends(require_owner), Depends(check_rate_limit)],
    )
    def runs_list() -> dict:
        return {"runs": list_runs()}

    @api.get(
        "/icp",
        dependencies=[Depends(require_owner), Depends(check_rate_limit)],
    )
    def icp_get() -> dict:
        return {"icp": get_icp()}

    @api.put(
        "/icp",
        dependencies=[Depends(require_owner), Depends(check_rate_limit)],
    )
    def icp_update(body: UpdateIcpRequest) -> dict:
        if body.max_employees < body.min_employees:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="max_employees must be >= min_employees.",
            )
        try:
            return {"icp": save_icp(body.industry, body.min_employees, body.max_employees)}
        except ValueError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(error),
            ) from None

    @api.get(
        "/lead-sets",
        dependencies=[Depends(require_owner), Depends(check_rate_limit)],
    )
    def lead_sets_list() -> dict:
        return {"lead_sets": list_lead_sets()}

    @api.post(
        "/lead-sets",
        status_code=status.HTTP_201_CREATED,
        dependencies=[Depends(require_owner), Depends(check_rate_limit)],
    )
    def lead_sets_create(body: CreateLeadSetRequest) -> dict:
        try:
            return {"lead_set": create_lead_set(body.name, body.lead_ids)}
        except Exception as error:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Could not create lead set: {type(error).__name__}",
            ) from None

    @api.post(
        "/lead-sets/{lead_set_id}/run",
        dependencies=[Depends(require_owner), Depends(check_rate_limit)],
    )
    def lead_set_run(lead_set_id: str, body: RunLeadSetRequest | None = None) -> dict:
        lead_set = get_lead_set(lead_set_id)
        if lead_set is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Lead set not found.",
            )
        question = body.question if body else None
        results = [start_workflow(lead_id, question) for lead_id in lead_set["lead_ids"]]
        return {
            "lead_set_id": lead_set["id"],
            "name": lead_set["name"],
            "results": results,
        }

    return api


app = create_app()