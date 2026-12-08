"""Aturan bisnis Aplikasi B: validasi command kapasitas dan aksi operator."""

import json

from .db import fetch_one, transaction
from .events import build_registration_event
from .timeutil import utc_now

COMMAND_TYPE = "RegisterParticipant"
SUPPORTED_COMMAND_SCHEMA = 1


class PermanentCommandError(ValueError):
    """Command tidak valid secara kontrak; tidak di-retry."""


class InvalidTransition(ValueError):
    """Transisi status tidak diizinkan."""


def validate_command(payload) -> None:
    if not isinstance(payload, dict):
        raise PermanentCommandError("payload harus berupa object JSON")
    if payload.get("type") != COMMAND_TYPE:
        raise PermanentCommandError(f"command type tidak dikenal: {payload.get('type')!r}")
    if payload.get("schema_version") != SUPPORTED_COMMAND_SCHEMA:
        raise PermanentCommandError(
            f"schema_version command tidak didukung: {payload.get('schema_version')!r}"
        )
    for field in ("message_id", "correlation_id", "transaction_id", "occurred_at", "data"):
        if not payload.get(field):
            raise PermanentCommandError(f"field wajib hilang/kosong: {field}")
    data = payload["data"]
    if not isinstance(data, dict):
        raise PermanentCommandError("data command harus berupa object")
    for field in ("registration_id", "session_id", "participant_name", "participant_email"):
        if not data.get(field):
            raise PermanentCommandError(f"field data wajib hilang/kosong: {field}")
    if data["registration_id"] != payload["transaction_id"]:
        raise PermanentCommandError("registration_id tidak sama dengan transaction_id")
    try:
        seats = int(data.get("seats"))
    except (TypeError, ValueError) as exc:
        raise PermanentCommandError("seats harus integer") from exc
    if seats < 1 or seats > 4:
        raise PermanentCommandError("seats harus di antara 1 dan 4")


async def handle_register_participant(db_path: str, payload: dict, attempts: int = 1) -> dict:
    validate_command(payload)
    message_id = payload["message_id"]
    transaction_id = payload["transaction_id"]
    data = payload["data"]
    seats = int(data["seats"])
    now = utc_now()

    async with transaction(db_path) as conn:
        inbox = await fetch_one(
            conn,
            "SELECT message_id, result FROM inbox_messages WHERE message_id = ?",
            (message_id,),
        )
        if inbox is not None:
            stored = None
            if inbox["result"]:
                try:
                    stored = json.loads(inbox["result"])
                except json.JSONDecodeError:
                    stored = None
            return {"duplicate": True, "result": stored}

        existing = await fetch_one(
            conn,
            "SELECT * FROM registrations WHERE transaction_id = ?",
            (transaction_id,),
        )
        if existing is not None:
            result = {
                "duplicate": True,
                "registration_id": existing["id"],
                "status": existing["status"],
            }
            await conn.execute(
                """
                INSERT OR IGNORE INTO inbox_messages (
                    message_id, message_type, transaction_id, attempts, processed_at, result
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (message_id, COMMAND_TYPE, transaction_id, attempts, now, json.dumps(result)),
            )
            return result

        session = await fetch_one(
            conn, "SELECT * FROM sessions WHERE id = ?", (data["session_id"],)
        )
        capacity = 0
        remaining_after = 0
        status = "REJECTED"
        reason = None

        if session is None:
            reason = "sesi tidak ditemukan"
        else:
            capacity = int(session["capacity"])
            used_row = await fetch_one(
                conn,
                "SELECT COALESCE(SUM(seats), 0) AS used FROM registrations "
                "WHERE session_id = ? AND status IN ('REGISTERED', 'ATTENDED')",
                (session["id"],),
            )
            used = int(used_row["used"])
            remaining = capacity - used
            remaining_after = remaining
            if session["status"] != "OPEN":
                reason = "sesi ditutup"
            elif seats > remaining:
                reason = f"kapasitas penuh (sisa {remaining})"
            else:
                status = "REGISTERED"
                remaining_after = remaining - seats

        await conn.execute(
            """
            INSERT INTO registrations (
                id, session_id, participant_name, participant_email, seats, status, reason,
                aggregate_version, transaction_id, correlation_id, created_at, updated_at, attended_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, NULL)
            """,
            (
                transaction_id,
                data["session_id"],
                data["participant_name"],
                data["participant_email"],
                seats,
                status,
                reason,
                transaction_id,
                payload["correlation_id"],
                now,
                now,
            ),
        )

        registration = await fetch_one(
            conn, "SELECT * FROM registrations WHERE id = ?", (transaction_id,)
        )
        event = build_registration_event(
            registration,
            previous_status=None,
            changed_by="system",
            occurred_at=now,
        )
        await conn.execute(
            """
            INSERT INTO outbox_events (
                event_id, aggregate_type, aggregate_id, aggregate_version, event_type,
                schema_version, payload, status, attempts, next_attempt_at, last_error, created_at, sent_at
            ) VALUES (?, 'registration', ?, ?, ?, 1, ?, 'PENDING', 0, NULL, NULL, ?, NULL)
            """,
            (
                event["event_id"],
                registration["id"],
                event["aggregate_version"],
                event["type"],
                json.dumps(event, ensure_ascii=False),
                now,
            ),
        )

        result = {
            "duplicate": False,
            "registration_id": registration["id"],
            "status": status,
            "reason": reason,
            "remaining": remaining_after,
            "capacity": capacity,
        }
        await conn.execute(
            """
            INSERT INTO inbox_messages (
                message_id, message_type, transaction_id, attempts, processed_at, result
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (message_id, COMMAND_TYPE, transaction_id, attempts, now, json.dumps(result)),
        )

    return result


async def operator_change_status(
    db_path: str,
    *,
    registration_id: str,
    action: str,
    reason: str | None,
    actor: str,
) -> dict:
    now = utc_now()
    async with transaction(db_path) as conn:
        registration = await fetch_one(
            conn, "SELECT * FROM registrations WHERE id = ?", (registration_id,)
        )
        if registration is None:
            raise LookupError("registrasi tidak ditemukan")

        current = registration["status"]
        if action == "attend":
            if current != "REGISTERED":
                raise InvalidTransition(f"status {current} tidak dapat ditandai hadir")
            new_status = "ATTENDED"
            new_reason = registration["reason"]
            attended_at = now
        elif action == "reject":
            if current != "REGISTERED":
                raise InvalidTransition(f"status {current} tidak dapat ditolak")
            new_status = "REJECTED"
            new_reason = (reason or "").strip() or "ditolak operator"
            attended_at = registration["attended_at"]
        else:
            raise InvalidTransition(f"aksi tidak dikenal: {action}")

        version = int(registration["aggregate_version"]) + 1
        await conn.execute(
            """
            UPDATE registrations
            SET status = ?, reason = ?, attended_at = ?, aggregate_version = ?, updated_at = ?
            WHERE id = ?
            """,
            (new_status, new_reason, attended_at, version, now, registration_id),
        )

        updated = await fetch_one(
            conn, "SELECT * FROM registrations WHERE id = ?", (registration_id,)
        )
        event = build_registration_event(
            updated,
            previous_status=current,
            changed_by=actor,
            occurred_at=now,
        )
        await conn.execute(
            """
            INSERT INTO outbox_events (
                event_id, aggregate_type, aggregate_id, aggregate_version, event_type,
                schema_version, payload, status, attempts, next_attempt_at, last_error, created_at, sent_at
            ) VALUES (?, 'registration', ?, ?, ?, 1, ?, 'PENDING', 0, NULL, NULL, ?, NULL)
            """,
            (
                event["event_id"],
                updated["id"],
                event["aggregate_version"],
                event["type"],
                json.dumps(event, ensure_ascii=False),
                now,
            ),
        )

    return dict(updated)


async def is_worker_paused(db_path: str) -> bool:
    from .db import connect

    conn = await connect(db_path)
    try:
        row = await fetch_one(conn, "SELECT paused FROM worker_control WHERE id = 'default'")
        return bool(row["paused"]) if row is not None else False
    finally:
        await conn.close()


async def set_worker_paused(db_path: str, paused: bool) -> None:
    async with transaction(db_path) as conn:
        await conn.execute(
            "UPDATE worker_control SET paused = ?, updated_at = ? WHERE id = 'default'",
            (1 if paused else 0, utc_now()),
        )
