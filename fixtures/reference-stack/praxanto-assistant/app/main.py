from fastapi import FastAPI
from pydantic import BaseModel

from .triage import suggest

app = FastAPI(title="Praxanto assistant")


class Description(BaseModel):
    description: str


@app.post("/triage")
def triage(body: Description):
    return {"suggestion": suggest(body.description)}
