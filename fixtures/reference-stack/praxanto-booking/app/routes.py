from fastapi import APIRouter, Header
from pydantic import BaseModel

from .billing_client import create_invoice
from .events import publish_booked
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
