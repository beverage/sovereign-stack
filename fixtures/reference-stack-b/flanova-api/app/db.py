import os

import psycopg
from psycopg.rows import dict_row


def _connect():
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row)


def walks_in(town: str) -> list[dict]:
    with _connect() as conn:
        return conn.execute("SELECT id, town, title, minutes, narrated FROM walks WHERE town = %s", (town,)).fetchall()


def record_purchase(walk_id: str, email: str, payment_id: str) -> None:
    with _connect() as conn:
        conn.execute(
            "INSERT INTO purchases (walk_id, email, payment_id) VALUES (%s, %s, %s)",
            (walk_id, email, payment_id),
        )
