import os

from supabase import create_client

_db = create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_ROLE_KEY"])


def free_slots() -> list[dict]:
    return _db.table("slots").select("id, practitioner, starts_at").eq("taken", False).execute().data


def insert_appointment(slot_id: str, patient_id: str) -> dict:
    _db.table("slots").update({"taken": True}).eq("id", slot_id).execute()
    row = {"slot_id": slot_id, "patient_id": patient_id, "status": "booked"}
    return _db.table("appointments").insert(row).execute().data[0]
