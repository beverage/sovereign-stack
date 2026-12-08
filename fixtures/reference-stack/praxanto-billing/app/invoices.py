from fastapi import APIRouter
from pydantic import BaseModel

from .db import save_invoice
from .payflows import payment_link


router = APIRouter()

CONSULTATION_FEE_CENTS = 3000


class InvoiceRequest(BaseModel):
    appointmentId: str
    patientId: str


@router.post("/invoices")
def create(request: InvoiceRequest):
    url = payment_link(request.appointmentId, CONSULTATION_FEE_CENTS)
    save_invoice(request.appointmentId, request.patientId, CONSULTATION_FEE_CENTS, url)
    return {"paymentUrl": url}
