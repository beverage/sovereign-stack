from fastapi import FastAPI

from .routes import router

app = FastAPI(title="Flanova API")
app.include_router(router)
