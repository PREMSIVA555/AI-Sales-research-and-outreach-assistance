import os
import sys

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.storage.db import connect_db


def upsert_workflow_run(
    thread_id: str,
    lead_id: str,
    status: str,
    *,
    draft_id: str | None = None,
    question: str | None = None,
    research_summary: str | None = None,
    fit: dict | None = None,
    error: str | None = None,
    trace_id: str | None = None,
) -> dict:
    fit_param = Jsonb(fit) if fit is not None else None
    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                INSERT INTO workflow_runs (
                    thread_id, lead_id, draft_id, question, status,
                    research_summary, fit_json, error, trace_id, updated_at
                )
                VALUES (%s, %s, %s::uuid, %s, %s, %s, %s, %s, %s, now())
                ON CONFLICT (thread_id) DO UPDATE
                SET draft_id = COALESCE(EXCLUDED.draft_id, workflow_runs.draft_id),
                    question = COALESCE(EXCLUDED.question, workflow_runs.question),
                    status = EXCLUDED.status,
                    research_summary = COALESCE(EXCLUDED.research_summary, workflow_runs.research_summary),
                    fit_json = COALESCE(EXCLUDED.fit_json, workflow_runs.fit_json),
                    error = EXCLUDED.error,
                    trace_id = COALESCE(EXCLUDED.trace_id, workflow_runs.trace_id),
                    updated_at = now()
                RETURNING thread_id, lead_id, draft_id::text AS draft_id, question,
                          status, research_summary, fit_json AS fit, error,
                          trace_id, created_at, updated_at
                """,
                (
                    thread_id,
                    lead_id,
                    draft_id,
                    question,
                    status,
                    research_summary,
                    fit_param,
                    error,
                    trace_id,
                ),
            )
            return cursor.fetchone()


def safe_upsert_workflow_run(*args, **kwargs) -> dict | None:
    if not os.getenv("POSTGRES_PASSWORD"):
        return None
    try:
        return upsert_workflow_run(*args, **kwargs)
    except Exception as error:
        print(
            f"Workflow run upsert failed: {type(error).__name__}: {error}",
            file=sys.stderr,
        )
        return None


def get_workflow_run(thread_id: str) -> dict | None:
    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT w.thread_id,
                       w.lead_id,
                       l.company,
                       l.contact_name,
                       l.contact_email AS "to",
                       l.industry,
                       l.employee_count,
                       w.draft_id::text AS draft_id,
                       d.subject,
                       d.body,
                       w.question,
                       w.status,
                       w.research_summary,
                       w.fit_json AS fit,
                       w.error,
                       w.trace_id,
                       a.decision,
                       a.decided_at,
                       o.status AS outbox_status,
                       o.queued_at,
                       w.created_at,
                       w.updated_at
                FROM workflow_runs w
                JOIN leads l ON l.id = w.lead_id
                LEFT JOIN outreach_drafts d ON d.id = w.draft_id
                LEFT JOIN approval_decisions a ON a.draft_id = w.draft_id
                LEFT JOIN outbox_messages o ON o.draft_id = w.draft_id
                WHERE w.thread_id = %s
                """,
                (thread_id,),
            )
            return cursor.fetchone()


def list_workflow_runs(limit: int = 50) -> list[dict]:
    safe_limit = max(1, min(int(limit), 200))
    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT w.thread_id,
                       w.lead_id,
                       l.company,
                       l.contact_name,
                       l.contact_email AS "to",
                       l.industry,
                       l.employee_count,
                       w.draft_id::text AS draft_id,
                       d.subject,
                       d.body,
                       w.question,
                       w.status,
                       w.research_summary,
                       w.fit_json AS fit,
                       w.error,
                       w.trace_id,
                       a.decision,
                       a.decided_at,
                       o.status AS outbox_status,
                       o.queued_at,
                       w.created_at,
                       w.updated_at
                FROM workflow_runs w
                JOIN leads l ON l.id = w.lead_id
                LEFT JOIN outreach_drafts d ON d.id = w.draft_id
                LEFT JOIN approval_decisions a ON a.draft_id = w.draft_id
                LEFT JOIN outbox_messages o ON o.draft_id = w.draft_id
                ORDER BY w.updated_at DESC
                LIMIT %s
                """,
                (safe_limit,),
            )
            return cursor.fetchall()
