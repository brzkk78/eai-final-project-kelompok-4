"""Query database Aplikasi B."""

import json
from uuid import uuid4

from .db import connect, fetch_all, fetch_one
from .timeutil import utc_after, utc_now

_SESSIONS_BASE = """
SELECT s.id, s.title, s.speaker, s.room, s.starts_at, s.ends_at, s.capacity, s.status,
       COALESCE(SUM(CASE WHEN r.status IN ('REGISTERED', 'ATTENDED') THEN r.seats ELSE 0 END), 0) AS used_seats,
       COALESCE(SUM(CASE WHEN r.status = 'ATTENDED' THEN r.seats ELSE 0 END), 0) AS attended_seats,
       COALESCE(SUM(CASE WHEN r.status = 'REGISTERED' THEN 1 ELSE 0 END), 0) AS registered_count,
       COALESCE(SUM(CASE WHEN r.status = 'ATTENDED' THEN 1 ELSE 0 END), 0) AS attended_count,
       COALESCE(SUM(CASE WHEN r.status = 'REJECTED' THEN 1 ELSE 0 END), 0) AS rejected_count
FROM sessions s
LEFT JOIN registrations r ON r.session_id = s.id
{where}
GROUP BY s.id
ORDER BY s.starts_at
"""

_REGISTRATIONS_BASE = """
SELECT r.id, r.session_id, r.participant_name, r.participant_email, r.seats,
       r.status, r.reason, r.aggregate_version, r.transaction_id, r.correlation_id,
       r.created_at, r.updated_at, r.attended_at,
       s.title AS session_title, s.starts_at AS session_starts_at, s.capacity AS session_capacity
FROM registrations r
LEFT JOIN sessions s ON s.id = r.session_id
"""


def session_dict(row) -> dict:
    capacity = int(row["capacity"])
    used = int(row["used_seats"])
    return {
        "id": row["id"],
        "title": row["title"],
        "speaker": row["speaker"],
        "room": row["room"],
        "starts_at": row["starts_at"],
        "ends_at": row["ends_at"],
        "capacity": capacity,
        "status": row["status"],
        "used_seats": used,
        "remaining_seats": max(0, capacity - used),
        "attended_seats": int(row["attended_seats"]),
        "registered_count": int(row["registered_count"]),
        "attended_count": int(row["attended_count"]),
        "rejected_count": int(row["rejected_count"]),
    }


def registration_dict(row) -> dict:
    return {
        "id": row["id"],
        "session_id": row["session_id"],
        "session_title": row["session_title"],
        "session_starts_at": row["session_starts_at"],
        "session_capacity": row["session_capacity"],
        "participant_name": row["participant_name"],
        "participant_email": row["participant_email"],
        "seats": row["seats"],
        "status": row["status"],
        "reason": row["reason"],
        "aggregate_version": row["aggregate_version"],
        "transaction_id": row["transaction_id"],
        "correlation_id": row["correlation_id"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "attended_at": row["attended_at"],
    }


async def list_sessions(db_path: str):
    conn = await connect(db_path)
    try:
        rows = await fetch_all(conn, _SESSIONS_BASE.format(where=""))
        return [session_dict(row) for row in rows]
    finally:
        await conn.close()


async def get_session(db_path: str, session_id: str):
    conn = await connect(db_path)
    try:
        row = await fetch_one(conn, _SESSIONS_BASE.format(where="WHERE s.id = ?"), (session_id,))
        return session_dict(row) if row is not None else None
    finally:
        await conn.close()


async def create_session(
    db_path: str, *, title: str, speaker: str, room: str,
    starts_at: str, ends_at: str, capacity: int,
):
    session_id = f"sesi-{uuid4().hex[:8]}"
    conn = await connect(db_path)
    try:
        await conn.execute(
            "INSERT INTO sessions (id, title, speaker, room, starts_at, ends_at, capacity, status) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 'OPEN')",
            (session_id, title, speaker, room, starts_at, ends_at, capacity),
        )
        await conn.commit()
    finally:
        await conn.close()
    return await get_session(db_path, session_id)


async def capacity_snapshot(db_path: str, session_id: str):
    session = await get_session(db_path, session_id)
    if session is None:
        return None
    return {
        "session_id": session["id"],
        "session_title": session["title"],
        "starts_at": session["starts_at"],
        "ends_at": session["ends_at"],
        "capacity": session["capacity"],
        "used": session["used_seats"],
        "remaining": session["remaining_seats"],
        "status": session["status"],
    }


async def list_registrations(db_path: str, status: str | None = None, session_id: str | None = None):
    clauses = []
    params = []
    if status:
        clauses.append("r.status = ?")
        params.append(status)
    if session_id:
        clauses.append("r.session_id = ?")
        params.append(session_id)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    conn = await connect(db_path)
    try:
        rows = await fetch_all(
            conn,
            f"{_REGISTRATIONS_BASE} {where} ORDER BY r.created_at DESC",
            tuple(params),
        )
        return [registration_dict(row) for row in rows]
    finally:
        await conn.close()


async def get_registration(db_path: str, registration_id: str):
    conn = await connect(db_path)
    try:
        row = await fetch_one(conn, f"{_REGISTRATIONS_BASE} WHERE r.id = ?", (registration_id,))
        return registration_dict(row) if row is not None else None
    finally:
        await conn.close()


async def list_registration_events(db_path: str, registration_id: str):
    conn = await connect(db_path)
    try:
        rows = await fetch_all(
            conn,
            "SELECT event_id, aggregate_version, event_type, status, payload, created_at, sent_at "
            "FROM outbox_events WHERE aggregate_id = ? ORDER BY aggregate_version, created_at",
            (registration_id,),
        )
    finally:
        await conn.close()
    result = []
    for row in rows:
        try:
            payload = json.loads(row["payload"])
        except json.JSONDecodeError:
            payload = None
        result.append(
            {
                "event_id": row["event_id"],
                "aggregate_version": row["aggregate_version"],
                "event_type": row["event_type"],
                "status": row["status"],
                "created_at": row["created_at"],
                "sent_at": row["sent_at"],
                "payload": payload,
            }
        )
    return result


async def summary(db_path: str) -> dict:
    conn = await connect(db_path)
    try:
        status_rows = await fetch_all(
            conn, "SELECT status, COUNT(*) AS total FROM registrations GROUP BY status"
        )
        counts = {row["status"]: int(row["total"]) for row in status_rows}
        session_row = await fetch_one(
            conn,
            "SELECT COUNT(*) AS total, COALESCE(SUM(CASE WHEN status = 'OPEN' THEN 1 ELSE 0 END), 0) AS open "
            "FROM sessions",
        )
        capacity_row = await fetch_one(conn, "SELECT COALESCE(SUM(capacity), 0) AS total FROM sessions")
        used_row = await fetch_one(
            conn,
            "SELECT COALESCE(SUM(seats), 0) AS total FROM registrations "
            "WHERE status IN ('REGISTERED', 'ATTENDED')",
        )
    finally:
        await conn.close()
    return {
        "registrations": {
            "total": sum(counts.values()),
            "registered": counts.get("REGISTERED", 0),
            "attended": counts.get("ATTENDED", 0),
            "rejected": counts.get("REJECTED", 0),
        },
        "sessions": {
            "total": int(session_row["total"]),
            "open": int(session_row["open"]),
        },
        "seats": {
            "capacity": int(capacity_row["total"]),
            "used": int(used_row["total"]),
        },
    }


async def worker_status(db_path: str) -> dict:
    conn = await connect(db_path)
    try:
        control = await fetch_one(conn, "SELECT paused, updated_at FROM worker_control WHERE id = 'default'")
        pending_outbox = await fetch_one(
            conn, "SELECT COUNT(*) AS total FROM outbox_events WHERE status = 'PENDING'"
        )
        failed_outbox = await fetch_one(
            conn, "SELECT COUNT(*) AS total FROM outbox_events WHERE status = 'FAILED'"
        )
        failed_commands = await fetch_one(
            conn, "SELECT COUNT(*) AS total FROM failed_messages WHERE replayed_at IS NULL"
        )
        processed = await fetch_one(
            conn, "SELECT COUNT(*) AS total, MAX(processed_at) AS last_at FROM inbox_messages"
        )
    finally:
        await conn.close()
    return {
        "paused": bool(control["paused"]) if control else False,
        "paused_updated_at": control["updated_at"] if control else None,
        "pending_events": int(pending_outbox["total"]),
        "failed_events": int(failed_outbox["total"]),
        "failed_commands": int(failed_commands["total"]),
        "processed_commands": int(processed["total"]),
        "last_processed_at": processed["last_at"],
    }


def retry_delay_seconds(attempt: int) -> float:
    return float(min(60, 2 ** max(0, attempt)))


async def due_outbox_events(db_path: str, limit: int = 20):
    conn = await connect(db_path)
    try:
        return await fetch_all(
            conn,
            """
            SELECT * FROM outbox_events
            WHERE status = 'PENDING'
              AND (next_attempt_at IS NULL OR next_attempt_at <= ?)
            ORDER BY created_at
            LIMIT ?
            """,
            (utc_now(), limit),
        )
    finally:
        await conn.close()


async def mark_event_sent(db_path: str, event_id: str) -> None:
    conn = await connect(db_path)
    try:
        await conn.execute("BEGIN IMMEDIATE")
        await conn.execute(
            "UPDATE outbox_events SET status = 'SENT', attempts = attempts + 1, sent_at = ?, last_error = NULL "
            "WHERE event_id = ? AND status = 'PENDING'",
            (utc_now(), event_id),
        )
        await conn.commit()
    except BaseException:
        await conn.rollback()
        raise
    finally:
        await conn.close()


async def mark_event_publish_failure(
    db_path: str, event_id: str, error: str, max_attempts: int
) -> dict:
    conn = await connect(db_path)
    try:
        await conn.execute("BEGIN IMMEDIATE")
        row = await fetch_one(conn, "SELECT event_id, attempts, status FROM outbox_events WHERE event_id = ?", (event_id,))
        if row is None or row["status"] != "PENDING":
            await conn.commit()
            return {"status": row["status"] if row is not None else "MISSING"}
        attempts = int(row["attempts"]) + 1
        if attempts >= max_attempts:
            await conn.execute(
                "UPDATE outbox_events SET status = 'FAILED', attempts = ?, last_error = ? WHERE event_id = ?",
                (attempts, error[:1000], event_id),
            )
            await conn.commit()
            return {"status": "FAILED", "attempts": attempts}
        next_attempt = utc_after(retry_delay_seconds(attempts))
        await conn.execute(
            "UPDATE outbox_events SET attempts = ?, next_attempt_at = ?, last_error = ? WHERE event_id = ?",
            (attempts, next_attempt, error[:1000], event_id),
        )
        await conn.commit()
        return {"status": "PENDING", "attempts": attempts, "next_attempt_at": next_attempt}
    except BaseException:
        await conn.rollback()
        raise
    finally:
        await conn.close()


async def list_failed_outbox_events(db_path: str):
    conn = await connect(db_path)
    try:
        return await fetch_all(
            conn,
            "SELECT event_id, aggregate_id, aggregate_version, event_type, attempts, last_error, created_at "
            "FROM outbox_events WHERE status = 'FAILED' ORDER BY created_at DESC",
        )
    finally:
        await conn.close()


async def retry_outbox_event(db_path: str, event_id: str) -> bool:
    conn = await connect(db_path)
    try:
        await conn.execute("BEGIN IMMEDIATE")
        row = await fetch_one(conn, "SELECT status FROM outbox_events WHERE event_id = ?", (event_id,))
        if row is None:
            await conn.commit()
            return False
        await conn.execute(
            "UPDATE outbox_events SET status = 'PENDING', attempts = 0, next_attempt_at = NULL "
            "WHERE event_id = ?",
            (event_id,),
        )
        await conn.commit()
        return True
    except BaseException:
        await conn.rollback()
        raise
    finally:
        await conn.close()


async def record_failed_message(
    db_path: str,
    *,
    source: str,
    message_id: str | None,
    message_type: str | None,
    payload: str,
    reason: str,
    attempts: int,
) -> str:
    failed_id = str(uuid4())
    conn = await connect(db_path)
    try:
        await conn.execute("BEGIN IMMEDIATE")
        await conn.execute(
            """
            INSERT INTO failed_messages (
                id, source, message_id, message_type, payload, reason, attempts, created_at, replayed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL)
            """,
            (failed_id, source, message_id, message_type, payload, reason[:2000], attempts, utc_now()),
        )
        await conn.commit()
    except BaseException:
        await conn.rollback()
        raise
    finally:
        await conn.close()
    return failed_id


async def list_failed_messages(db_path: str):
    conn = await connect(db_path)
    try:
        return await fetch_all(
            conn,
            "SELECT id, source, message_id, message_type, attempts, reason, created_at, replayed_at "
            "FROM failed_messages ORDER BY created_at DESC",
        )
    finally:
        await conn.close()


async def get_failed_message(db_path: str, failed_id: str):
    conn = await connect(db_path)
    try:
        return await fetch_one(
            conn, "SELECT * FROM failed_messages WHERE id = ?", (failed_id,)
        )
    finally:
        await conn.close()


async def mark_failed_message_replayed(db_path: str, failed_id: str) -> None:
    conn = await connect(db_path)
    try:
        await conn.execute("BEGIN IMMEDIATE")
        await conn.execute(
            "UPDATE failed_messages SET replayed_at = ? WHERE id = ?",
            (utc_now(), failed_id),
        )
        await conn.commit()
    except BaseException:
        await conn.rollback()
        raise
    finally:
        await conn.close()
