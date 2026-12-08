"""Demo replay Kafka A dengan consumer group BARU dan database read model terpisah.

Tidak menyentuh group utama maupun database utama, tidak mengulang command bisnis.
Jalankan: python -m app.replay
"""

import asyncio
import json
import logging
import os
import time

from aiokafka import AIOKafkaConsumer

from .config import Settings
from .db import connect, init_db
from .timeutil import utc_now

log = logging.getLogger("app-a.replay")


async def run() -> None:
    base = Settings.from_env()
    replay_db = os.environ.get("REPLAY_DB_PATH", "./data/replay_read_model.db")
    group = os.environ.get("REPLAY_CONSUMER_GROUP", f"demo-replay-{int(time.time())}")
    await init_db(replay_db)

    consumer = AIOKafkaConsumer(
        base.event_topic,
        bootstrap_servers=[item.strip() for item in base.kafka_bootstrap.split(",") if item.strip()],
        group_id=group,
        enable_auto_commit=True,
        auto_offset_reset="earliest",
    )
    await consumer.start()
    print(f"replay group={group} db={replay_db}")
    idle_polls = 0
    applied = 0
    try:
        while idle_polls < 5:
            records = await consumer.getmany(timeout_ms=1000, max_records=100)
            if not records:
                idle_polls += 1
                continue
            idle_polls = 0
            conn = await connect(replay_db)
            try:
                await conn.execute("BEGIN IMMEDIATE")
                for messages in records.values():
                    for message in messages:
                        try:
                            event = json.loads(message.value.decode("utf-8"))
                        except (UnicodeDecodeError, json.JSONDecodeError):
                            continue
                        await conn.execute(
                            """
                            INSERT OR IGNORE INTO replay_events (
                                event_id, transaction_id, status, aggregate_version, occurred_at, replayed_at
                            ) VALUES (?, ?, ?, ?, ?, ?)
                            """,
                            (
                                event.get("event_id"),
                                event.get("transaction_id"),
                                (event.get("data") or {}).get("status"),
                                event.get("aggregate_version"),
                                event.get("occurred_at"),
                                utc_now(),
                            ),
                        )
                        applied += 1
                await conn.commit()
            finally:
                await conn.close()
    finally:
        await consumer.stop()
    print(json.dumps({"consumer_group": group, "replay_db": replay_db, "events": applied}))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run())
