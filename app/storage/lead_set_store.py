from psycopg.rows import dict_row

from app.storage.db import connect_db


def create_lead_set(name: str, lead_ids: list[str]) -> dict:
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("Lead set name cannot be empty.")

    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                INSERT INTO lead_sets (name)
                VALUES (%s)
                RETURNING id::text AS id, name, created_at
                """,
                (clean_name,),
            )
            lead_set = cursor.fetchone()

            for lead_id in dict.fromkeys(lead_ids):
                cursor.execute(
                    """
                    INSERT INTO lead_set_members (lead_set_id, lead_id)
                    VALUES (%s::uuid, %s)
                    ON CONFLICT (lead_set_id, lead_id) DO NOTHING
                    """,
                    (lead_set["id"], lead_id),
                )

            cursor.execute(
                """
                SELECT lead_id
                FROM lead_set_members
                WHERE lead_set_id = %s::uuid
                ORDER BY lead_id
                """,
                (lead_set["id"],),
            )
            lead_set["lead_ids"] = [row["lead_id"] for row in cursor.fetchall()]

    return lead_set


def get_lead_set(lead_set_id: str) -> dict | None:
    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT id::text AS id, name, created_at
                FROM lead_sets
                WHERE id = %s::uuid
                """,
                (lead_set_id,),
            )
            lead_set = cursor.fetchone()

            if lead_set is None:
                return None

            cursor.execute(
                """
                SELECT lead_id
                FROM lead_set_members
                WHERE lead_set_id = %s::uuid
                ORDER BY lead_id
                """,
                (lead_set_id,),
            )
            lead_set["lead_ids"] = [row["lead_id"] for row in cursor.fetchall()]

    return lead_set


def list_lead_sets() -> list[dict]:
    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT id::text AS id, name, created_at
                FROM lead_sets
                ORDER BY created_at DESC
                """
            )
            sets = cursor.fetchall()

            for lead_set in sets:
                cursor.execute(
                    """
                    SELECT lead_id
                    FROM lead_set_members
                    WHERE lead_set_id = %s::uuid
                    ORDER BY lead_id
                    """,
                    (lead_set["id"],),
                )
                lead_set["lead_ids"] = [row["lead_id"] for row in cursor.fetchall()]

    return sets
