from psycopg.rows import dict_row

from app.sales.fit import DEFAULT_ICP
from app.storage.db import connect_db


def get_icp() -> dict:
    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT industry, min_employees, max_employees, description, updated_at
                FROM icp_settings
                WHERE id = 1
                """
            )
            row = cursor.fetchone()

    if row is None:
        return dict(DEFAULT_ICP)
    return row


def save_icp(
    industry: str,
    min_employees: int,
    max_employees: int,
    description: str | None = None,
) -> dict:
    clean_industry = industry.strip()
    if not clean_industry:
        raise ValueError("Industry cannot be empty.")
    if min_employees < 0 or max_employees < min_employees:
        raise ValueError("Employee range is invalid.")

    clean_description = (
        DEFAULT_ICP["description"]
        if description is None
        else description.strip()
    )

    with connect_db() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                INSERT INTO icp_settings (
                    id, industry, min_employees, max_employees, description, updated_at
                )
                VALUES (1, %s, %s, %s, %s, now())
                ON CONFLICT (id) DO UPDATE
                SET industry = EXCLUDED.industry,
                    min_employees = EXCLUDED.min_employees,
                    max_employees = EXCLUDED.max_employees,
                    description = EXCLUDED.description,
                    updated_at = now()
                RETURNING industry, min_employees, max_employees, description, updated_at
                """,
                (clean_industry, min_employees, max_employees, clean_description),
            )
            return cursor.fetchone()
