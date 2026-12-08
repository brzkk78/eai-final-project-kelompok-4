"""Consumer Kafka A -> read model. Auto-commit dimatikan; commit setelah DB commit."""

import asyncio
import json
import logging

from aiokafka import AIOKafkaConsumer

from .config import Settings
from .events import InvalidEvent, apply_event

log = logging.getLogger("app-a.consumer")


async def run(settings: Settings) -> None:
    while True:
        consumer = AIOKafkaConsumer(
            settings.event_topic,
            bootstrap_servers=[item.strip() for item in settings.kafka_bootstrap.split(",") if item.strip()],
            group_id=settings.consumer_group,
            enable_auto_commit=False,
            auto_offset_reset="earliest",
        )
        try:
            await consumer.start()
            log.info("consumer Kafka terhubung, group=%s", settings.consumer_group)
            async for message in consumer:
                try:
                    event = json.loads(message.value.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    log.warning("event bukan JSON valid (offset %s): %s", message.offset, exc)
                    await consumer.commit()
                    continue
                try:
                    outcome = await apply_event(settings.db_path, event)
                except InvalidEvent as exc:
                    log.warning("event tidak valid (offset %s) diabaikan: %s", message.offset, exc)
                    await consumer.commit()
                    continue
                # Kegagalan tak terduga: jangan commit, hentikan consumer lalu
                # ulang dari offset terakhir yang tersimpan.
                await consumer.commit()
                log.info("event %s offset %s -> %s", event.get("event_id"), message.offset, outcome)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("consumer Kafka error: %s", exc)
            await asyncio.sleep(5)
        finally:
            await consumer.stop()
