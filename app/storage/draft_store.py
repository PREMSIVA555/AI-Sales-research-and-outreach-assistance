from psycopg.rows import dict_row

from app.storage.db import connect_db


def save_draft(draft: dict) -> dict:
    if draft.get("status") != "draft":
        raise ValueError("Only drafts can be saved.")

    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                INSERT INTO outreach_drafts
                    (lead_id, recipient, subject, body)
                VALUES (%s, %s, %s, %s)
                RETURNING id::text AS id, lead_id,
                          recipient AS "to", subject, body, created_at
                """,
                (
                    draft["lead_id"],
                    draft["to"],
                    draft["subject"],
                    draft["body"],
                ),
            )
            saved = cursor.fetchone()

    saved["status"] = "draft"
    return saved


def get_draft(draft_id: str) -> dict | None:
    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT id::text AS id, lead_id,
                       recipient AS "to", subject, body, created_at
                FROM outreach_drafts
                WHERE id = %s::uuid
                """,
                (draft_id,),
            )
            draft = cursor.fetchone()

    if draft is not None:
        draft["status"] = "draft"
    return draft



def update_draft(draft_id: str, subject: str, body: str) -> dict | None:
    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                UPDATE outreach_drafts
                SET subject = %s, body = %s
                WHERE id = %s::uuid
                  AND NOT EXISTS (
                      SELECT 1 FROM approval_decisions WHERE draft_id = %s::uuid
                  )
                RETURNING id::text AS id, lead_id,
                          recipient AS "to", subject, body, created_at
                """,
                (subject, body, draft_id, draft_id),
            )
            draft = cursor.fetchone()

    if draft is not None:
        draft["status"] = "draft"
    return draft


def list_draft_runs() -> list[dict]:
    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT d.id::text AS draft_id,
                       d.lead_id,
                       l.company,
                       l.contact_name,
                       l.industry,
                       l.employee_count,
                       d.recipient AS "to",
                       d.subject,
                       d.body,
                       d.created_at,
                       a.decision,
                       a.decided_at,
                       o.status AS outbox_status,
                       o.queued_at
                FROM outreach_drafts d
                JOIN leads l ON l.id = d.lead_id
                LEFT JOIN approval_decisions a ON a.draft_id = d.id
                LEFT JOIN outbox_messages o ON o.draft_id = d.id
                ORDER BY d.created_at DESC
                LIMIT 50
                """
            )
            return cursor.fetchall()