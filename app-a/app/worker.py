import asyncio
import logging

from . import consumer, dispatcher
from .config import Settings
from .db import init_db


async def run() -> None:
    settings = Settings.from_env()
    await init_db(settings.db_path)
    await asyncio.gather(dispatcher.run(settings), consumer.run(settings))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
