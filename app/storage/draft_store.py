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