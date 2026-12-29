import os
import secrets
import time
from collections import deque
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, status
from fastapi.responses import FileResponse
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command
from pydantic import BaseModel, Field

from app.delivery.mcp_mailer import deliver_queued_message as default_deliver_message
from app.delivery.outbox_worker import OutboxWorker
from app.llm import LLMError, LLMRateLimitError, LLMTimeoutError
from app.storage.activity_store import (
    list_activity_events as default_list_activity_events,
    list_thread_events as default_list_thread_events,
    safe_record_activity as default_record_activity,
)
from app.storage.db import connect_db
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
from app.storage.outbox_store import list_outbox_messages
from app.storage.run_store import (
    get_workflow_run as default_get_workflow_run,
    safe_upsert_workflow_run,
)
from app.workflow.graph import build_graph
from app.workflow.run import get_conninfo, record_workflow_result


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
    industry: str = Field(default="B2B software", min_length=1)
    min_employees: int = Field(default=10, ge=0)
    max_employees: int = Field(default=200, ge=0)
    description: str | None = None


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


def _raise_llm_http_error(error: LLMError) -> None:
    if isinstance(error, LLMRateLimitError):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(error),
        ) from None
    if isinstance(error, LLMTimeoutError):
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail=str(error),
        ) from None
    raise HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail=str(error),
    ) from None


def default_start_workflow(lead_id: str, question: str | None = None) -> dict:
    thread_id = uuid4().hex[:12]
    config = {"configurable": {"thread_id": thread_id}}
    payload = {"lead_id": lead_id}
    if question:
        payload["question"] = question

    safe_upsert_workflow_run(thread_id, lead_id, "running", question=question)
    default_record_activity(
        "run_started",
        f"Started workflow run for lead {lead_id}.",
        thread_id=thread_id,
        lead_id=lead_id,
        details={"source": "api", "has_question": bool(question)},
    )

    try:
        with PostgresSaver.from_conn_string(get_conninfo()) as checkpointer:
            checkpointer.setup()
            graph = build_graph(checkpointer=checkpointer, get_icp=default_get_icp)
            result = graph.invoke(payload, config)
    except Exception as error:
        safe_upsert_workflow_run(
            thread_id,
            lead_id,
            "failed",
            question=question,
            error=f"{type(error).__name__}: {error}",
        )
        default_record_activity(
            "run_failed",
            f"Workflow run failed for lead {lead_id}: {type(error).__name__}.",
            level="error",
            thread_id=thread_id,
            lead_id=lead_id,
            details={"source": "api", "error_type": type(error).__name__, "error": str(error)},
        )
        raise

    record_workflow_result(thread_id, lead_id, result, question=question, source="api")
    return _format_result(thread_id, result)


def default_resume_workflow(thread_id: str, decision: str) -> dict:
    config = {"configurable": {"thread_id": thread_id}}
    try:
        with PostgresSaver.from_conn_string(get_conninfo()) as checkpointer:
            checkpointer.setup()
            graph = build_graph(checkpointer=checkpointer, get_icp=default_get_icp)
            result = graph.invoke(Command(resume=decision), config)
    except Exception as error:
        default_record_activity(
            "run_failed",
            f"Resume failed for thread {thread_id}: {type(error).__name__}.",
            level="error",
            thread_id=thread_id,
            details={"source": "api", "error_type": type(error).__name__, "error": str(error)},
        )
        raise

    record_workflow_result(thread_id, None, result, source="api")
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
    get_run: Callable[[str], dict | None] = default_get_workflow_run,
    list_thread_events: Callable[[str], list[dict]] = default_list_thread_events,
    list_activity: Callable[..., list[dict]] = default_list_activity_events,
    log_activity: Callable[..., dict | None] = default_record_activity,
    get_icp: Callable[[], dict] = default_get_icp,
    save_icp: Callable[..., dict] = default_save_icp,
    list_lead_sets: Callable[[], list[dict]] = default_list_lead_sets,
    create_lead_set: Callable[[str, list[str]], dict] = default_create_lead_set,
    get_lead_set: Callable[[str], dict | None] = default_get_lead_set,
    start_workflow: Callable[[str, str | None], dict] = default_start_workflow,
    resume_workflow: Callable[[str, str], dict] = default_resume_workflow,
    outbox_worker: OutboxWorker | None = None,
    enable_outbox_worker: bool = False,
    rate_limit_per_minute: int = 30,
) -> FastAPI:
    worker = outbox_worker if outbox_worker is not None else OutboxWorker(
        deliver=deliver_message,
        log_activity=log_activity,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        should_start = (
            enable_outbox_worker
            and bool(os.getenv("POSTGRES_PASSWORD"))
            and os.getenv("OUTBOX_AUTOSEND", "1") != "0"
        )
        if should_start:
            worker.start()
        try:
            yield
        finally:
            if should_start:
                worker.stop()

    api = FastAPI(
        title="AI Sales Research & Outreach Assistant",
        version="0.2.0",
        lifespan=lifespan,
    )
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
        try:
            return start_workflow(body.lead_id, body.question)
        except LLMError as error:
            _raise_llm_http_error(error)

    @api.post(
        "/workflows/{thread_id}/resume",
        dependencies=[Depends(require_owner), Depends(check_rate_limit)],
    )
    def workflow_resume(thread_id: str, body: ResumeWorkflowRequest) -> dict:
        try:
            result = resume_workflow(thread_id, body.decision)
        except LLMError as error:
            _raise_llm_http_error(error)
        decision_event = (
            "approval_approved" if body.decision == "APPROVE" else "approval_rejected"
        )
        log_activity(
            decision_event,
            f"Approval decision recorded for thread {thread_id}: {result.get('status')}.",
            level="info" if body.decision == "APPROVE" else "warn",
            thread_id=thread_id,
            details={"status": result.get("status")},
        )
        return result

    @api.get(
        "/outbox",
        dependencies=[Depends(require_owner), Depends(check_rate_limit)],
    )
    def outbox() -> dict:
        return {"messages": list_outbox(), "worker": worker.get_status()}

    @api.get(
        "/outbox/status",
        dependencies=[Depends(require_owner), Depends(check_rate_limit)],
    )
    def outbox_status() -> dict:
        return {"worker": worker.get_status()}

    @api.post(
        "/outbox/pause",
        dependencies=[Depends(require_owner), Depends(check_rate_limit)],
    )
    def outbox_pause() -> dict:
        return {"worker": worker.pause()}

    @api.post(
        "/outbox/resume",
        dependencies=[Depends(require_owner), Depends(check_rate_limit)],
    )
    def outbox_resume() -> dict:
        return {"worker": worker.resume()}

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
            log_activity(
                "email_failed",
                f"Email delivery failed for draft {draft_id}: {result.get('error', 'unknown error')}",
                level="error",
                draft_id=draft_id,
                details={"mode": result.get("mode"), "error": result.get("error")},
            )
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=result.get("error", "MCP email delivery failed."),
            )
        event_type = "email_dry_run" if result.get("mode") == "dry_run" else "email_sent"
        log_activity(
            event_type,
            f"Email delivery result for draft {draft_id}: {result.get('status')} ({result.get('mode')}).",
            draft_id=draft_id,
            details={"status": result.get("status"), "mode": result.get("mode")},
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
            lead = add_lead(body.model_dump())
        except Exception as error:
            log_activity(
                "lead_create_failed",
                f"Could not create lead {body.id}: {type(error).__name__}.",
                level="error",
                lead_id=body.id,
            )
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Could not create lead: {type(error).__name__}",
            ) from None
        log_activity(
            "lead_created",
            f"Added lead {body.company} ({body.id}).",
            lead_id=body.id,
        )
        return {"lead": lead}

    @api.post(
        "/leads/bulk",
        dependencies=[Depends(require_owner), Depends(check_rate_limit)],
    )
    def leads_bulk_create(body: BulkLeadsRequest) -> dict:
        try:
            payload = [item.model_dump() for item in body.leads]
            result = bulk_add_leads(payload)
        except Exception as error:
            log_activity(
                "leads_import_failed",
                f"Bulk lead import failed: {type(error).__name__}.",
                level="error",
            )
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Could not import leads: {type(error).__name__}",
            ) from None
        log_activity(
            "leads_imported",
            f"Imported {result.get('inserted', 0)} lead(s), skipped {result.get('skipped', 0)}.",
            details=result,
        )
        return result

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
        log_activity(
            "draft_edited",
            f"Edited draft {draft_id}.",
            draft_id=draft_id,
        )
        return {"draft": updated}

    @api.get(
        "/runs",
        dependencies=[Depends(require_owner), Depends(check_rate_limit)],
    )
    def runs_list() -> dict:
        return {"runs": list_runs()}

    @api.get(
        "/runs/{thread_id}",
        dependencies=[Depends(require_owner), Depends(check_rate_limit)],
    )
    def run_detail(thread_id: str) -> dict:
        run = get_run(thread_id)
        if run is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Workflow run not found.",
            )
        events = list_thread_events(thread_id)
        return {"run": run, "events": events}

    @api.get(
        "/activity",
        dependencies=[Depends(require_owner), Depends(check_rate_limit)],
    )
    def activity_list(
        limit: int = Query(default=100, ge=1, le=500),
        level: str | None = Query(default=None),
        thread_id: str | None = Query(default=None),
        lead_id: str | None = Query(default=None),
    ) -> dict:
        try:
            events = list_activity(
                limit=limit,
                level=level,
                thread_id=thread_id,
                lead_id=lead_id,
            )
        except ValueError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(error),
            ) from None
        return {"events": events}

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
            if body.description is not None:
                icp = save_icp(
                    body.industry,
                    body.min_employees,
                    body.max_employees,
                    body.description,
                )
            else:
                icp = save_icp(
                    body.industry,
                    body.min_employees,
                    body.max_employees,
                )
        except ValueError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(error),
            ) from None
        log_activity(
            "icp_updated",
            f"Updated ICP settings ({body.industry}, {body.min_employees}-{body.max_employees}).",
            details={
                "industry": body.industry,
                "min_employees": body.min_employees,
                "max_employees": body.max_employees,
                "has_description": bool(body.description),
            },
        )
        return {"icp": icp}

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
            lead_set = create_lead_set(body.name, body.lead_ids)
        except Exception as error:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Could not create lead set: {type(error).__name__}",
            ) from None
        log_activity(
            "lead_set_created",
            f"Created lead set '{body.name}' with {len(body.lead_ids)} lead(s).",
            details={"lead_ids": body.lead_ids},
        )
        return {"lead_set": lead_set}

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
        results: list[dict] = []
        for lead_id in lead_set["lead_ids"]:
            try:
                results.append(start_workflow(lead_id, question))
            except LLMError as error:
                _raise_llm_http_error(error)
        return {
            "lead_set_id": lead_set["id"],
            "name": lead_set["name"],
            "results": results,
        }

    return api


app = create_app(enable_outbox_worker=True)
