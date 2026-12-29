import os
import sys

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.storage.db import connect_db

VALID_LEVELS = {"info", "warn", "error"}


def _sanitize_details(details: dict | None) -> dict:
    if not details:
        return {}
    blocked = {"api_key", "authorization", "password", "secret", "smtp_password", "token"}
    sanitized: dict = {}
    for key, value in details.items():
        if str(key).lower() in blocked:
            continue
        sanitized[str(key)] = value
    return sanitized


def record_activity(
    event_type: str,
    message: str,
    *,
    level: str = "info",
    thread_id: str | None = None,
    draft_id: str | None = None,
    lead_id: str | None = None,
    details: dict | None = None,
) -> dict:
    clean_level = level if level in VALID_LEVELS else "info"
    clean_details = _sanitize_details(details)

    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                INSERT INTO activity_events
                    (thread_id, draft_id, lead_id, event_type, level, message, details)
                VALUES (%s, %s::uuid, %s, %s, %s, %s, %s)
                RETURNING id, thread_id, draft_id::text AS draft_id, lead_id,
                          event_type, level, message, details, created_at
                """,
                (
                    thread_id,
                    draft_id,
                    lead_id,
                    event_type,
                    clean_level,
                    message,
                    Jsonb(clean_details),
                ),
            )
            return cursor.fetchone()


def safe_record_activity(
    event_type: str,
    message: str,
    **kwargs,
) -> dict | None:
    if not os.getenv("POSTGRES_PASSWORD"):
        return None
    try:
        return record_activity(event_type, message, **kwargs)
    except Exception as error:
        print(
            f"Activity log write failed ({event_type}): {type(error).__name__}: {error}",
            file=sys.stderr,
        )
        return None


def list_activity_events(
    *,
    limit: int = 100,
    level: str | None = None,
    thread_id: str | None = None,
    lead_id: str | None = None,
) -> list[dict]:
    safe_limit = max(1, min(int(limit), 500))
    clauses: list[str] = []
    params: list = []

    if level:
        clean_level = level.strip().lower()
        if clean_level not in VALID_LEVELS:
            raise ValueError("level must be info, warn, or error.")
        clauses.append("level = %s")
        params.append(clean_level)
    if thread_id:
        clauses.append("thread_id = %s")
        params.append(thread_id)
    if lead_id:
        clauses.append("lead_id = %s")
        params.append(lead_id)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(safe_limit)

    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                f"""
                SELECT id, thread_id, draft_id::text AS draft_id, lead_id,
                       event_type, level, message, details, created_at
                FROM activity_events
                {where_sql}
                ORDER BY created_at DESC, id DESC
                LIMIT %s
                """,
                tuple(params),
            )
            return cursor.fetchall()


def list_thread_events(thread_id: str) -> list[dict]:
    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT id, thread_id, draft_id::text AS draft_id, lead_id,
                       event_type, level, message, details, created_at
                FROM activity_events
                WHERE thread_id = %s
                ORDER BY created_at ASC, id ASC
                """,
                (thread_id,),
            )
            return cursor.fetchall()
