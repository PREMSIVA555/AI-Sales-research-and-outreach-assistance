from psycopg.rows import dict_row

from app.storage.db import connect_db


def get_lead_from_db(lead_id: str) -> dict | None:
    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT id, company, website, contact_name,
                       contact_email, industry, employee_count
                FROM leads
                WHERE id = %s
                """,
                (lead_id,),
            )
            return cursor.fetchone()