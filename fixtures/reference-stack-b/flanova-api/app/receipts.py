import os

import httpx

REGION = os.environ.get("SCW_DEFAULT_REGION", "fr-par")
EMAILS = f"https://api.scaleway.com/transactional-email/v1alpha1/regions/{REGION}/emails"


def send_receipt(to: str, walk_id: str, checkout: str) -> None:
    """Emails the visitor the page where the walk is paid, so the purchase can be finished later."""
    httpx.post(
        EMAILS,
        headers={"X-Auth-Token": os.environ["SCW_SECRET_KEY"]},
        json={
            "from": {"email": "walks@flanova.example", "name": "Flanova"},
            "to": [{"email": to}],
            "subject": "Your Flanova walk",
            "text": f"Thank you for choosing walk {walk_id}. Pay and listen here: {checkout}",
            "project_id": os.environ["SCW_DEFAULT_PROJECT_ID"],
        },
        timeout=10,
    ).raise_for_status()
