"""Pemulihan manual outbox A: lihat status dan retry command gagal."""

import argparse
import asyncio
import json

from .config import Settings
from .db import init_db
from . import outbox


async def _list(settings: Settings) -> None:
    rows = await outbox.list_outbox_commands(settings.db_path)
    print(json.dumps([dict(row) for row in rows], indent=2, default=str))


async def _retry(settings: Settings, message_id: str) -> None:
    ok = await outbox.reset_failed_outbox(settings.db_path, message_id)
    print(json.dumps({"message_id": message_id, "reset": ok}))


def main() -> None:
    parser = argparse.ArgumentParser(description="Outbox A CLI")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="Tampilkan seluruh outbox command")
    retry = sub.add_parser("retry", help="Kembalikan command FAILED ke PENDING")
    retry.add_argument("message_id")
    args = parser.parse_args()

    settings = Settings.from_env()

    async def runner():
        await init_db(settings.db_path)
        if args.command == "list":
            await _list(settings)
        else:
            await _retry(settings, args.message_id)

    asyncio.run(runner())


if __name__ == "__main__":
    main()
