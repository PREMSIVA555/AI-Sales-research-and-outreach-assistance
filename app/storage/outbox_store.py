from psycopg.rows import dict_row

from app.storage.db import connect_db

VALID_OUTBOX_STATUSES = {"queued", "sending", "sent", "dry_run", "failed"}


def queue_message(draft_id: str) -> dict:
    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                INSERT INTO outbox_messages
                    (draft_id, lead_id, recipient, subject, body)
                SELECT d.id, d.lead_id, d.recipient, d.subject, d.body
                FROM outreach_drafts d
                JOIN approval_decisions a ON a.draft_id = d.id
                WHERE d.id = %s::uuid
                  AND a.decision = 'approved'
                RETURNING draft_id::text AS draft_id, lead_id,
                          recipient AS "to", subject, body, status,
                          attempts, last_error, delivery_mode, queued_at, sent_at, updated_at
                """,
                (draft_id,),
            )
            message = cursor.fetchone()

    if message is None:
        raise ValueError("Only approved drafts can be queued.")

    return message


def get_outbox_message(draft_id: str) -> dict | None:
    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT draft_id::text AS draft_id, lead_id,
                       recipient AS "to", subject, body, status,
                       attempts, last_error, delivery_mode, queued_at, sent_at, updated_at
                FROM outbox_messages
                WHERE draft_id = %s::uuid
                """,
                (draft_id,),
            )
            return cursor.fetchone()


def get_next_queued_outbox_message() -> dict | None:
    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT draft_id::text AS draft_id, lead_id,
                       recipient AS "to", subject, body, status,
                       attempts, last_error, delivery_mode, queued_at, sent_at, updated_at
                FROM outbox_messages
                WHERE status = 'queued'
                ORDER BY queued_at ASC
                LIMIT 1
                """
            )
            return cursor.fetchone()


def list_outbox_messages() -> list[dict]:
    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT draft_id::text AS draft_id, lead_id,
                       recipient AS "to", subject, body, status,
                       attempts, last_error, delivery_mode, queued_at, sent_at, updated_at
                FROM outbox_messages
                ORDER BY queued_at DESC
                """
            )
            return cursor.fetchall()


def mark_outbox_status(
    draft_id: str,
    status: str,
    *,
    last_error: str | None = None,
    delivery_mode: str | None = None,
) -> dict | None:
    if status not in VALID_OUTBOX_STATUSES:
        raise ValueError(
            "Outbox status must be queued, sending, sent, dry_run, or failed."
        )

    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                UPDATE outbox_messages
                SET status = %s,
                    last_error = %s,
                    delivery_mode = COALESCE(%s, delivery_mode),
                    sent_at = CASE WHEN %s = 'sent' THEN now() ELSE sent_at END,
                    updated_at = now()
                WHERE draft_id = %s::uuid
                RETURNING draft_id::text AS draft_id, lead_id,
                          recipient AS "to", subject, body, status,
                          attempts, last_error, delivery_mode, queued_at, sent_at, updated_at
                """,
                (status, last_error, delivery_mode, status, draft_id),
            )
            return cursor.fetchone()
