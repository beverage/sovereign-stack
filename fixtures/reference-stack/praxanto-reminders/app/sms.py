import os

import httpx

SMS_API = os.environ["SMS_API_URL"]
SENDER = os.environ.get("SMS_SENDER", "Praxanto")


def send_reminder(appointment: dict) -> None:
    """A text message the day before. Which company carries it is not written anywhere in this repository."""
    httpx.post(
        f"{SMS_API}/messages",
        json={"from": SENDER, "to": appointment["patient_phone"], "text": f"Reminder: {appointment['starts_at']}"},
        timeout=10,
    )
