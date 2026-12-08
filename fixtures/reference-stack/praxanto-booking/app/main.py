from fastapi import FastAPI

from .routes import router

app = FastAPI(title="Praxanto booking")
app.include_router(router)
