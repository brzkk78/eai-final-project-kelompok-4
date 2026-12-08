import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api import build_router
from .config import Settings
from .db import init_db


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await init_db(settings.db_path)
        yield

    app = FastAPI(
        title="Aplikasi B - Pengelola Peserta Workshop",
        version="1.0.0",
        description="Sumber kebenaran sesi/registrasi, gRPC CheckSessionCapacity, worker command, outbox event Kafka.",
        lifespan=lifespan,
    )
    app.include_router(build_router(settings))
    app.mount("/static", StaticFiles(directory=settings.static_dir), name="static")

    @app.get("/", include_in_schema=False)
    async def index():
        return FileResponse(os.path.join(settings.static_dir, "index.html"))

    return app


app = create_app()
