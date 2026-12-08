"""Worker B: consumer RabbitMQ (pause/resume) + dispatcher outbox -> Kafka."""

import asyncio
import json
import logging

import aio_pika
from aiokafka import AIOKafkaProducer

from . import repository, service
from .config import Settings
from .db import init_db
from .timeutil import utc_now

log = logging.getLogger("app-b.worker")

RETRY_HEADER = "x-retry-count"


async def _handle_message(settings: Settings, exchange, message: aio_pika.IncomingMessage) -> None:
    headers = dict(message.headers or {})
    try:
        attempt = int(headers.get(RETRY_HEADER, 0) or 0)
    except (TypeError, ValueError):
        attempt = 0

    raw = message.body.decode("utf-8", "replace")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        await repository.record_failed_message(
            settings.db_path,
            source="rabbitmq",
            message_id=message.message_id,
            message_type=message.type,
            payload=raw,
            reason=f"payload bukan JSON valid: {exc}",
            attempts=attempt + 1,
        )
        await message.ack()
        return

    try:
        result = await service.handle_register_participant(
            settings.db_path, payload, attempts=attempt + 1
        )
        log.info(
            "command %s diproses: status=%s duplicate=%s",
            message.message_id,
            result.get("status"),
            result.get("duplicate"),
        )
        await message.ack()
    except service.PermanentCommandError as exc:
        log.warning("command %s gagal permanen: %s", message.message_id, exc)
        await repository.record_failed_message(
            settings.db_path,
            source="rabbitmq",
            message_id=message.message_id,
            message_type=message.type,
            payload=raw,
            reason=str(exc),
            attempts=attempt + 1,
        )
        await message.ack()
    except Exception as exc:
        log.exception("command %s gagal diproses", message.message_id)
        if attempt + 1 >= settings.max_consumer_retries:
            await repository.record_failed_message(
                settings.db_path,
                source="rabbitmq",
                message_id=message.message_id,
                message_type=message.type,
                payload=raw,
                reason=f"retry habis: {exc}",
                attempts=attempt + 1,
            )
            await message.ack()
            return
        try:
            retry_message = aio_pika.Message(
                body=message.body,
                content_type="application/json",
                message_id=message.message_id,
                correlation_id=message.correlation_id,
                type=message.type,
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                headers={**headers, RETRY_HEADER: attempt + 1},
            )
            await exchange.publish(retry_message, routing_key=settings.command_routing_key)
            await message.ack()
            await asyncio.sleep(repository.retry_delay_seconds(attempt))
        except Exception:
            log.exception("gagal republish, pesan akan dikembalikan ke queue")
            await message.nack(requeue=True)


async def consume_loop(settings: Settings) -> None:
    while True:
        connection = None
        try:
            connection = await aio_pika.connect_robust(settings.rabbitmq_url)
            channel = await connection.channel(publisher_confirms=True)
            exchange = await channel.declare_exchange(
                settings.command_exchange, aio_pika.ExchangeType.DIRECT, durable=True
            )
            queue = await channel.declare_queue(settings.command_queue, durable=True)
            await queue.bind(exchange, routing_key=settings.command_routing_key)
            await channel.set_qos(prefetch_count=1)
            log.info("worker B terhubung, queue=%s", settings.command_queue)

            consumer_tag = None
            while True:
                try:
                    paused = await service.is_worker_paused(settings.db_path)
                except Exception as exc:
                    log.warning("gagal membaca status pause: %s", exc)
                    await asyncio.sleep(2)
                    continue

                if paused and consumer_tag is not None:
                    await queue.cancel(consumer_tag)
                    consumer_tag = None
                    log.info("worker dijeda operator")
                elif not paused and consumer_tag is None:
                    consumer_tag = await queue.consume(
                        lambda message: _handle_message(settings, exchange, message)
                    )
                    log.info("worker aktif, consumer_tag=%s", consumer_tag)
                await asyncio.sleep(2)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("koneksi worker bermasalah: %s", exc)
            await asyncio.sleep(3)
        finally:
            if connection is not None:
                try:
                    await connection.close()
                except Exception:
                    pass


async def dispatch_loop(settings: Settings) -> None:
    while True:
        producer = None
        try:
            producer = AIOKafkaProducer(
                bootstrap_servers=[
                    item.strip() for item in settings.kafka_bootstrap.split(",") if item.strip()
                ],
                acks="all",
            )
            await producer.start()
            log.info("dispatcher event terhubung ke Kafka")

            while True:
                rows = await repository.due_outbox_events(settings.db_path)
                for row in rows:
                    event = json.loads(row["payload"])
                    try:
                        await producer.send_and_wait(
                            settings.event_topic,
                            value=row["payload"].encode("utf-8"),
                            key=(event.get("transaction_id") or "").encode("utf-8"),
                            headers=[
                                ("schema_version", str(event.get("schema_version", 1)).encode()),
                                ("event_type", (event.get("type") or "").encode("utf-8")),
                            ],
                        )
                    except Exception as exc:
                        log.warning("publish event %s gagal: %s", row["event_id"], exc)
                        await repository.mark_event_publish_failure(
                            settings.db_path, row["event_id"], str(exc), settings.max_publish_attempts
                        )
                        raise
                    await repository.mark_event_sent(settings.db_path, row["event_id"])
                    log.info("event %s terkirim", row["event_id"])
                await asyncio.sleep(1)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("dispatcher event bermasalah: %s", exc)
            await asyncio.sleep(5)
        finally:
            if producer is not None:
                try:
                    await producer.stop()
                except Exception:
                    pass


async def run() -> None:
    settings = Settings.from_env()
    await init_db(settings.db_path)
    await asyncio.gather(consume_loop(settings), dispatch_loop(settings))


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
