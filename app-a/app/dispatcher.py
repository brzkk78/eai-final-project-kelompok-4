"""Dispatcher outbox A: publish command ke RabbitMQ dengan publisher confirm."""

import asyncio
import json
import logging

import aio_pika

from . import outbox
from .config import Settings

log = logging.getLogger("app-a.dispatcher")


async def run(settings: Settings) -> None:
    while True:
        try:
            connection = await aio_pika.connect_robust(settings.rabbitmq_url)
            try:
                channel = await connection.channel(publisher_confirms=True)
                exchange = await channel.declare_exchange(
                    settings.command_exchange, aio_pika.ExchangeType.DIRECT, durable=True
                )
                queue = await channel.declare_queue(settings.command_queue, durable=True)
                await queue.bind(exchange, routing_key=settings.command_routing_key)
                log.info("dispatcher terhubung ke RabbitMQ")

                while True:
                    rows = await outbox.due_outbox_commands(settings.db_path)
                    for row in rows:
                        payload = json.loads(row["payload"])
                        message = aio_pika.Message(
                            body=row["payload"].encode("utf-8"),
                            content_type="application/json",
                            message_id=row["message_id"],
                            correlation_id=payload.get("correlation_id"),
                            type=row["command_type"],
                            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                            headers={"schema_version": payload.get("schema_version", 1)},
                        )
                        try:
                            await exchange.publish(message, routing_key=settings.command_routing_key)
                        except Exception as exc:
                            log.warning("publish gagal %s: %s", row["message_id"], exc)
                            await outbox.mark_publish_failure(
                                settings.db_path,
                                row["message_id"],
                                str(exc),
                                settings.max_publish_attempts,
                            )
                            raise
                        await outbox.mark_command_sent(settings.db_path, row["message_id"])
                        log.info("command terkirim %s", row["message_id"])
                    await asyncio.sleep(1)
            finally:
                try:
                    await connection.close()
                except Exception:
                    pass
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("dispatcher terputus: %s", exc)
            await asyncio.sleep(3)
