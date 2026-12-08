import os

import psycopg


def save_invoice(appointment_id: str, patient_id: str, amount_cents: int, payment_url: str) -> None:
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        conn.execute(
            "INSERT INTO invoices (appointment_id, patient_id, amount_cents, payment_url) VALUES (%s, %s, %s, %s)",
            (appointment_id, patient_id, amount_cents, payment_url),
        )
