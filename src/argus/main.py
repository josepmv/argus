from contextlib import asynccontextmanager

from fastapi import FastAPI
from nicegui import ui

from argus.api import router as api_router
from argus.config import settings
from argus.db import init_db
from argus.ui import register_ui


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Argus", lifespan=lifespan)
app.include_router(api_router)

register_ui()
ui.run_with(
    app,
    title="Argus — Hello World",
    storage_secret=settings.storage_secret,
)
