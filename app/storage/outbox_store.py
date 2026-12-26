from psycopg.rows import dict_row

from app.storage.db import connect_db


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
                          recipient AS "to", subject, body, status, queued_at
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
                       recipient AS "to", subject, body, status, queued_at
                FROM outbox_messages
                WHERE draft_id = %s::uuid
                """,
                (draft_id,),
            )
            return cursor.fetchone()


def list_outbox_messages() -> list[dict]:
    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT draft_id::text AS draft_id, lead_id,
                       recipient AS "to", subject, body, status, queued_at
                FROM outbox_messages
                ORDER BY queued_at DESC
                """
            )
            return cursor.fetchall()


def mark_outbox_status(draft_id: str, status: str) -> dict | None:
    if status not in {"queued", "sent", "failed"}:
        raise ValueError("Outbox status must be queued, sent, or failed.")

    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                UPDATE outbox_messages
                SET status = %s
                WHERE draft_id = %s::uuid
                RETURNING draft_id::text AS draft_id, lead_id,
                          recipient AS "to", subject, body, status, queued_at
                """,
                (status, draft_id),
            )
            return cursor.fetchone()