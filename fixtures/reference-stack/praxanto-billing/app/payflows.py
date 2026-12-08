import os

import httpx

API = os.environ["PAYFLOWS_API_URL"]
CLIENT_ID = os.environ["PAYFLOWS_CLIENT_ID"]
CLIENT_SECRET = os.environ["PAYFLOWS_CLIENT_SECRET"]


def _token() -> str:
    response = httpx.post(f"{API}/oauth/token", auth=(CLIENT_ID, CLIENT_SECRET), timeout=10)
    response.raise_for_status()
    return response.json()["access_token"]


def payment_link(reference: str, amount_cents: int) -> str:
    """Creates an invoice with the payment provider and returns the link where it is paid."""
    response = httpx.post(
        f"{API}/invoices",
        headers={"authorization": f"Bearer {_token()}"},
        json={"reference": reference, "amount": amount_cents, "currency": "EUR"},
        timeout=10,
    )
    response.raise_for_status()
    return response.json()["payment_url"]
