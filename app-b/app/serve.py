"""Entrypoint B: API HTTP + server gRPC dalam satu proses."""

import asyncio
import logging

import uvicorn

from .config import Settings
from .db import init_db
from .grpc_server import build_server
from .main import create_app


async def main() -> None:
    settings = Settings.from_env()
    await init_db(settings.db_path)
    grpc_server = build_server(settings)
    await grpc_server.start()
    logging.getLogger("app-b.serve").info("gRPC siap di port %s", settings.grpc_port)

    config = uvicorn.Config(
        create_app(settings),
        host="0.0.0.0",
        port=settings.api_port,
        log_level="info",
    )
    server = uvicorn.Server(config)
    try:
        await server.serve()
    finally:
        await grpc_server.stop(grace=1)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    asyncio.run(main())
