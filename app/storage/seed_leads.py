from app.storage.db import connect_db
from app.sales.leads import load_leads


def seed_leads() -> None:
    leads = load_leads()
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
                    lead["website"],
                    lead["contact_name"],
                    lead["contact_email"],
                    lead["industry"],
                    lead["employee_count"],
                ),
            )
            inserted += cursor.rowcount

    print(f"Inserted {inserted} leads.")


if __name__ == "__main__":
    seed_leads()