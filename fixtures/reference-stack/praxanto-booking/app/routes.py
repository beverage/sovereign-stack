from fastapi import APIRouter, Header, UploadFile
from pydantic import BaseModel

from .billing_client import create_invoice
from .events import publish_booked
from .referrals import referral_link, store_referral
from .store import free_slots, insert_appointment


router = APIRouter()


class Booking(BaseModel):
    slotId: str


@router.get("/slots")
def slots():
    return free_slots()


@router.post("/appointments")
def book(booking: Booking, x_praxanto_user: str = Header()):
    appointment = insert_appointment(booking.slotId, x_praxanto_user)
    appointment["invoiceUrl"] = create_invoice(appointment["id"], x_praxanto_user)
    publish_booked(appointment)
    return appointment


@router.post("/appointments/{appointment_id}/referral")
async def attach_referral(appointment_id: str, letter: UploadFile):
    name = store_referral(appointment_id, await letter.read(), letter.content_type or "application/pdf")
    return {"referral": referral_link(name)}
