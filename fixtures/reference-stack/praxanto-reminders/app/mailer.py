import os

import resend

resend.api_key = os.environ["RESEND_API_KEY"]


def send_confirmation(appointment: dict) -> None:
    resend.Emails.send({
        "from": "Praxanto <rendezvous@praxanto.example>",
        "to": appointment["patient_email"],
        "subject": "Your appointment is booked",
        "text": f"See you on {appointment['starts_at']}.",
    })
