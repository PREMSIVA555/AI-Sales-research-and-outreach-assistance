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
def list_leads_from_db() -> list[dict]:
    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT id, company, website, contact_name,
                       contact_email, industry, employee_count
                FROM leads
                ORDER BY created_at DESC, id ASC
                """
            )
            return cursor.fetchall()


def add_lead_to_db(lead: dict) -> dict:
    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                INSERT INTO leads (
                    id, company, website, contact_name,
                    contact_email, industry, employee_count
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                RETURNING id, company, website, contact_name,
                          contact_email, industry, employee_count
                """,
                (
                    lead["id"],
                    lead["company"],
                    lead.get("website"),
                    lead.get("contact_name"),
                    lead.get("contact_email"),
                    lead.get("industry"),
                    lead.get("employee_count"),
                ),
            )
            return cursor.fetchone()


def add_leads_bulk(leads: list[dict]) -> dict:
    inserted = 0
    with connect_db() as connection:
        for lead in leads:
            cursor = connection.execute(
                """
                INSERT INTO leads (
                    id, company, website, contact_name,
                    contact_email, industry, employee_count
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO NOTHING
                """,
                (
                    lead["id"],
                    lead["company"],
                    lead.get("website"),
                    lead.get("contact_name"),
                    lead.get("contact_email"),
                    lead.get("industry"),
                    lead.get("employee_count"),
                ),
            )
            inserted += cursor.rowcount

    total = len(leads)
    return {"inserted": inserted, "skipped": total - inserted, "total": total}