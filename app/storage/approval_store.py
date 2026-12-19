from psycopg.rows import dict_row

from app.storage.db import connect_db


def record_decision(draft_id: str, decision: str) -> dict:
    if decision not in {"approved", "rejected"}:
        raise ValueError("Decision must be approved or rejected.")

    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                INSERT INTO approval_decisions (draft_id, decision)
                VALUES (%s::uuid, %s)
                RETURNING draft_id::text AS draft_id, decision, decided_at
                """,
                (draft_id, decision),
            )
            return cursor.fetchone()


def get_decision(draft_id: str) -> dict | None:
    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT draft_id::text AS draft_id, decision, decided_at
                FROM approval_decisions
                WHERE draft_id = %s::uuid
                """,
                (draft_id,),
            )
            return cursor.fetchone()
            