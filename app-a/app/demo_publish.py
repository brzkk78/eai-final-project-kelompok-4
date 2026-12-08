"""Utilitas demo: menerbitkan command ke RabbitMQ (valid/duplikat/invalid).

Contoh:
  python -m app.demo_publish --mode duplicate --session-id sesi-02
  python -m app.demo_publish --mode invalid --session-id sesi-02
"""

import argparse
import asyncio
import json
from uuid import uuid4

import aio_pika

from .config import Settings


def build_envelope(args, transaction_id: str, correlation_id: str) -> dict:
    schema_version = 99 if args.mode == "invalid" else 1
    return {
        "message_id": args.message_id or str(uuid4()),
        "type": "RegisterParticipant",
        "schema_version": schema_version,
        "correlation_id": correlation_id,
        "transaction_id": transaction_id,
        "occurred_at": "2026-12-08T10:00:00.000Z",
        "data": {
            "registration_id": transaction_id,
            "session_id": args.session_id,
            "participant_name": args.name,
            "participant_email": args.email,
            "seats": args.seats,
        },
    }


async def publish(settings: Settings, body: str, copies: int) -> None:
    envelope = json.loads(body)
    connection = await aio_pika.connect_robust(settings.rabbitmq_url)
    try:
        channel = await connection.channel(publisher_confirms=True)
        exchange = await channel.declare_exchange(
            settings.command_exchange, aio_pika.ExchangeType.DIRECT, durable=True
        )
        queue = await channel.declare_queue(settings.command_queue, durable=True)
        await queue.bind(exchange, routing_key=settings.command_routing_key)
        for _ in range(copies):
            message = aio_pika.Message(
                body=body.encode("utf-8"),
                content_type="application/json",
                message_id=envelope.get("message_id"),
                correlation_id=envelope.get("correlation_id"),
                type=envelope.get("type"),
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            )
            await exchange.publish(message, routing_key=settings.command_routing_key)
    finally:
        await connection.close()


async def main() -> None:
    parser = argparse.ArgumentParser(description="Publish command demo untuk Aplikasi B")
    parser.add_argument("--mode", choices=["valid", "duplicate", "invalid"], default="valid")
    parser.add_argument("--session-id", default="sesi-02")
    parser.add_argument("--seats", type=int, default=1)
    parser.add_argument("--name", default="Demo RabbitMQ")
    parser.add_argument("--email", default="demo@example.com")
    parser.add_argument("--message-id", default=None)
    args = parser.parse_args()

    settings = Settings.from_env()
    transaction_id = str(uuid4())
    correlation_id = str(uuid4())
    envelope = build_envelope(args, transaction_id, correlation_id)
    body = json.dumps(envelope, ensure_ascii=False)
    copies = 2 if args.mode == "duplicate" else 1

    await publish(settings, body, copies)
    print(
        json.dumps(
            {
                "published": copies,
                "mode": args.mode,
                "message_id": envelope["message_id"],
                "transaction_id": transaction_id,
                "session_id": args.session_id,
            }
        )
    )


if __name__ == "__main__":
    asyncio.run(main())
