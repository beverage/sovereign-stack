import os

import httpx
from fastapi import Header, HTTPException

HANKO_API_URL = os.environ["HANKO_API_URL"]


def signed_in(authorization: str = Header()) -> None:
    """Checks the visitor's session with the sign-in service. Refuses the request when it is not valid."""
    token = authorization.removeprefix("Bearer ")
    answer = httpx.post(f"{HANKO_API_URL}/sessions/validate", json={"session_token": token}, timeout=10)
    if not answer.json().get("is_valid", False):
        raise HTTPException(status_code=401)
