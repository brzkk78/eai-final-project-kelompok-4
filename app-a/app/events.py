"""Penerapan event Kafka B -> read model/timeline A dengan version guard."""

import json

from .db import fetch_one, transaction
from .timeutil import utc_now

EVENT_TYPE = "registration.status.changed"
SUPPORTED_SCHEMA_VERSION = 1
APPLIED_STATUSES = {"REGISTERED", "REJECTED", "ATTENDED"}

REQUIRED_FIELDS = (
    "event_id",
    "type",
    "schema_version",
    "correlation_id",
    "transaction_id",
    "occurred_at",
    "aggregate_id",
    "aggregate_version",
    "data",
)


class InvalidEvent(ValueError):
    pass


def validate_event(event) -> None:
    if not isinstance(event, dict):
        raise InvalidEvent("event harus berupa object JSON")
    missing = [field for field in REQUIRED_FIELDS if field not in event]
    if missing:
        raise InvalidEvent(f"field wajib hilang: {', '.join(missing)}")
    if event["type"] != EVENT_TYPE:
        raise InvalidEvent(f"event type tidak dikenal: {event['type']}")
    if event["schema_version"] != SUPPORTED_SCHEMA_VERSION:
        raise InvalidEvent(f"schema_version tidak didukung: {event['schema_version']}")
    data = event["data"]
    if not isinstance(data, dict):
        raise InvalidEvent("data event harus berupa object")
    if data.get("status") not in APPLIED_STATUSES:
        raise InvalidEvent(f"status tidak dikenal: {data.get('status')}")
    try:
        int(event["aggregate_version"])
    except (TypeError, ValueError) as exc:
        raise InvalidEvent("aggregate_version harus integer") from exc


def _default_note(status: str, data: dict) -> str:
    if status == "REGISTERED":
        return "Pendaftaran diterima pengelola"
    if status == "ATTENDED":
        return "Peserta ditandai hadir oleh operator"
    return data.get("reason") or "Pendaftaran ditolak"


async def apply_event(db_path: str, event) -> str:
    """Return: applied | duplicate | stale | unknown_transaction.

    Aturan:
    - event_id unik -> duplikat diabaikan.
    - aggregate_version <= versi tersimpan -> tidak menimpa (version guard).
    - transaksi tidak dikenal -> diabaikan (event milik data lain).
    """
    validate_event(event)
    event_id = event["event_id"]
    transaction_id = event["transaction_id"]
    version = int(event["aggregate_version"])
    data = event["data"]
    status = data["status"]
    occurred_at = event["occurred_at"]
    note = data.get("reason") or _default_note(status, data)
    now = utc_now()

    async with transaction(db_path) as conn:
        duplicate = await fetch_one(
            conn, "SELECT event_id FROM processed_events WHERE event_id = ?", (event_id,)
        )
        if duplicate is not None:
            return "duplicate"

        registration = await fetch_one(
            conn,
            "SELECT id, aggregate_version FROM registrations WHERE id = ?",
            (transaction_id,),
        )
        if registration is None:
            return "unknown_transaction"

        if version <= int(registration["aggregate_version"]):
            await conn.execute(
                """
                INSERT INTO processed_events (
                    event_id, transaction_id, aggregate_version, event_type, status, processed_at
                ) VALUES (?, ?, ?, ?, 'stale', ?)
                """,
                (event_id, transaction_id, version, EVENT_TYPE, now),
            )
            return "stale"

        await conn.execute(
            """
            UPDATE registrations
            SET status = ?, reason = ?, aggregate_version = ?, updated_at = ?
            WHERE id = ?
            """,
            (status, data.get("reason"), version, now, transaction_id),
        )
        await conn.execute(
            """
            INSERT INTO timeline (
                event_id, transaction_id, aggregate_version, status, note, occurred_at, recorded_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (event_id, transaction_id, version, status, note, occurred_at, now),
        )
        await conn.execute(
            """
            INSERT INTO processed_events (
                event_id, transaction_id, aggregate_version, event_type, status, processed_at
            ) VALUES (?, ?, ?, ?, 'applied', ?)
            """,
            (event_id, transaction_id, version, EVENT_TYPE, now),
        )
    return "applied"


def parse_event(raw: bytes) -> dict:
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InvalidEvent(f"payload bukan JSON valid: {exc}") from exc
