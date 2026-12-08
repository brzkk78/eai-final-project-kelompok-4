"""Publish ulang pesan gagal ke RabbitMQ (pemulihan manual)."""

import aio_pika

from .config import Settings


async def publish_raw(settings: Settings, body: str, *, message_id: str | None = None) -> None:
    connection = await aio_pika.connect_robust(settings.rabbitmq_url)
    try:
        channel = await connection.channel(publisher_confirms=True)
        exchange = await channel.declare_exchange(
            settings.command_exchange, aio_pika.ExchangeType.DIRECT, durable=True
        )
        queue = await channel.declare_queue(settings.command_queue, durable=True)
        await queue.bind(exchange, routing_key=settings.command_routing_key)
        message = aio_pika.Message(
            body=body.encode("utf-8"),
            content_type="application/json",
            message_id=message_id,
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
        )
        await exchange.publish(message, routing_key=settings.command_routing_key)
    finally:
        await connection.close()
