from .model import complete
from .tracing import traced

PROMPT = (
    "A patient describes why they want an appointment. Answer with one of: general practice, "
    "dermatology, physiotherapy, paediatrics. Give no medical advice.\n\nPatient: {description}"
)


@traced("triage")
def suggest(description: str) -> str:
    return complete(PROMPT.format(description=description)).strip().lower()
