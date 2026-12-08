from fastapi import APIRouter, Depends
from pydantic import BaseModel

from .audio import audio_url
from .db import record_purchase, walks_in
from .jobs import request_narration
from .payments import checkout_url
from .receipts import send_receipt
from .session import signed_in


router = APIRouter()


class Purchase(BaseModel):
    walkId: str
    email: str


@router.get("/walks")
def walks(town: str):
    found = walks_in(town)
    for walk in found:
        walk["audioUrl"] = audio_url(walk["id"]) if walk["narrated"] else None
    return found


@router.post("/purchases", dependencies=[Depends(signed_in)])
def purchase(body: Purchase):
    url, payment_id = checkout_url(body.walkId)
    record_purchase(body.walkId, body.email, payment_id)
    request_narration(body.walkId)
    send_receipt(body.email, body.walkId, url)
    return {"checkoutUrl": url}
