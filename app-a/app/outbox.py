"""Transactional outbox untuk command A -> RabbitMQ -> B.

Penulisan registrasi (pending) dan command outbox terjadi dalam satu transaksi
database. Dispatcher kemudian menerbitkan command dengan publisher confirm.
"""

import json
from uuid import uuid4

from .db import connect, fetch_all, fetch_one, transaction
from .timeutil import utc_after, utc_now

COMMAND_TYPE = "RegisterParticipant"


def retry_delay_seconds(attempt: int) -> float:
    return float(min(60, 2 ** max(0, attempt)))


def build_command_envelope(
    *,
    message_id: str,
    registration_id: str,
    correlation_id: str,
    session_id: str,
    participant_name: str,
    participant_email: str,
    seats: int,
    occurred_at: str,
) -> dict:
    return {
        "message_id": message_id,
        "type": COMMAND_TYPE,
        "schema_version": 1,
        "correlation_id": correlation_id,
        "transaction_id": registration_id,
        "occurred_at": occurred_at,
        "data": {
            "registration_id": registration_id,
            "session_id": session_id,
            "participant_name": participant_name,
            "participant_email": participant_email,
            "seats": seats,
        },
    }


async def create_pending_registration(
    db_path: str,
    *,
    registration_id: str,
    participant_id: str,
    session_id: str,
    session_title: str,
    session_starts_at: str | None,
    participant_name: str,
    participant_email: str,
    seats: int,
    correlation_id: str,
) -> dict:
    now = utc_now()
    message_id = str(uuid4())
    envelope = build_command_envelope(
        message_id=message_id,
        registration_id=registration_id,
        correlation_id=correlation_id,
        session_id=session_id,
        participant_name=participant_name,
        participant_email=participant_email,
        seats=seats,
        occurred_at=now,
    )
    payload = json.dumps(envelope, ensure_ascii=False)
    async with transaction(db_path) as conn:
        await conn.execute(
            """
            INSERT INTO registrations (
                id, participant_id, session_id, session_title, session_starts_at,
                participant_name, participant_email, seats, status, reason,
                aggregate_version, correlation_id, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', NULL, 0, ?, ?, ?)
            """,
            (
                registration_id,
                participant_id,
                session_id,
                session_title,
                session_starts_at,
                participant_name,
                participant_email,
                seats,
                correlation_id,
                now,
                now,
            ),
        )
        await conn.execute(
            """
            INSERT INTO outbox_commands (
                message_id, transaction_id, command_type, payload, status,
                attempts, next_attempt_at, last_error, created_at, sent_at
            ) VALUES (?, ?, ?, ?, 'PENDING', 0, NULL, NULL, ?, NULL)
            """,
            (message_id, registration_id, COMMAND_TYPE, payload, now),
        )
    return envelope


async def due_outbox_commands(db_path: str, limit: int = 20):
    now = utc_now()
    conn = await connect(db_path)
    try:
        return await fetch_all(
            conn,
            """
            SELECT * FROM outbox_commands
            WHERE status = 'PENDING'
              AND (next_attempt_at IS NULL OR next_attempt_at <= ?)
            ORDER BY created_at
            LIMIT ?
            """,
            (now, limit),
        )
    finally:
        await conn.close()


async def mark_command_sent(db_path: str, message_id: str) -> None:
    async with transaction(db_path) as conn:
        await conn.execute(
            """
            UPDATE outbox_commands
            SET status = 'SENT', attempts = attempts + 1, sent_at = ?, last_error = NULL
            WHERE message_id = ? AND status = 'PENDING'
            """,
            (utc_now(), message_id),
        )


async def mark_publish_failure(
    db_path: str,
    message_id: str,
    error: str,
    max_attempts: int,
) -> dict:
    now = utc_now()
    async with transaction(db_path) as conn:
        row = await fetch_one(
            conn,
            "SELECT message_id, transaction_id, attempts, status FROM outbox_commands WHERE message_id = ?",
            (message_id,),
        )
        if row is None or row["status"] != "PENDING":
            return {"status": row["status"] if row is not None else "MISSING"}

        attempts = int(row["attempts"]) + 1
        if attempts >= max_attempts:
            await conn.execute(
                """
                UPDATE outbox_commands
                SET status = 'FAILED', attempts = ?, last_error = ?
                WHERE message_id = ?
                """,
                (attempts, error[:1000], message_id),
            )
            await conn.execute(
                """
                UPDATE registrations
                SET status = 'FAILED',
                    reason = 'Command gagal dikirim ke RabbitMQ setelah retry habis',
                    updated_at = ?
                WHERE id = ? AND status = 'PENDING'
                """,
                (now, row["transaction_id"]),
            )
            registration = await fetch_one(
                conn,
                "SELECT aggregate_version FROM registrations WHERE id = ?",
                (row["transaction_id"],),
            )
            version = int(registration["aggregate_version"]) if registration is not None else 0
            await conn.execute(
                """
                INSERT OR IGNORE INTO timeline (
                    event_id, transaction_id, aggregate_version, status, note, occurred_at, recorded_at
                ) VALUES (?, ?, ?, 'FAILED', ?, ?, ?)
                """,
                (
                    f"outbox-failed-{message_id}",
                    row["transaction_id"],
                    version,
                    f"Pengiriman command gagal: {error[:300]}",
                    now,
                    now,
                ),
            )
            return {"status": "FAILED", "attempts": attempts}

        delay = retry_delay_seconds(attempts)
        next_attempt = utc_after(delay)
        await conn.execute(
            """
            UPDATE outbox_commands
            SET attempts = ?, next_attempt_at = ?, last_error = ?
            WHERE message_id = ?
            """,
            (attempts, next_attempt, error[:1000], message_id),
        )
        return {"status": "PENDING", "attempts": attempts, "next_attempt_at": next_attempt}


async def reset_failed_outbox(db_path: str, message_id: str) -> bool:
    async with transaction(db_path) as conn:
        row = await fetch_one(
            conn,
            "SELECT status FROM outbox_commands WHERE message_id = ?",
            (message_id,),
        )
        if row is None:
            return False
        await conn.execute(
            """
            UPDATE outbox_commands
            SET status = 'PENDING', attempts = 0, next_attempt_at = NULL
            WHERE message_id = ?
            """,
            (message_id,),
        )
        await conn.execute(
            """
            UPDATE registrations
            SET status = 'PENDING', reason = NULL, updated_at = ?
            WHERE id = (SELECT transaction_id FROM outbox_commands WHERE message_id = ?)
              AND status = 'FAILED'
            """,
            (utc_now(), message_id),
        )
    return True


async def list_outbox_commands(db_path: str):
    conn = await connect(db_path)
    try:
        return await fetch_all(
            conn,
            "SELECT message_id, transaction_id, status, attempts, last_error, created_at, sent_at "
            "FROM outbox_commands ORDER BY created_at DESC",
        )
    finally:
        await conn.close()
