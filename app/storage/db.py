import os

import psycopg


def connect_db():
    password = os.getenv("POSTGRES_PASSWORD")
    if not password:
        raise RuntimeError("Set POSTGRES_PASSWORD before connecting.")

    return psycopg.connect(
        host=os.getenv("POSTGRES_HOST", "127.0.0.1"),
        port=int(os.getenv("POSTGRES_PORT", "5433")),
        dbname="sales_agent",
        user="sales_agent",
        password=password,
        connect_timeout=5,
    )


if __name__ == "__main__":
    with connect_db() as connection:
        row = connection.execute(
            "SELECT current_database(), current_user"
        ).fetchone()
        print(row)