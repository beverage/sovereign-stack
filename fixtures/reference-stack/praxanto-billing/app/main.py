from fastapi import FastAPI

from .invoices import router

app = FastAPI(title="Praxanto billing")
app.include_router(router)
