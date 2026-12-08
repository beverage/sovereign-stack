import os

import httpx

BILLING = os.environ["PRAXANTO_BILLING_URL"]


def create_invoice(appointment_id: str, patient_id: str) -> str:
    """Asks the billing service for an invoice and returns the link where the patient pays."""
    response = httpx.post(
        f"{BILLING}/invoices",
        json={"appointmentId": appointment_id, "patientId": patient_id},
        timeout=10,
    )
    response.raise_for_status()
    return response.json()["paymentUrl"]
