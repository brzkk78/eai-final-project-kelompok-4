"""Query baca/tulis read model Aplikasi A."""

from .db import connect, fetch_all, fetch_one


async def list_registrations(db_path: str, participant_id: str):
    conn = await connect(db_path)
    try:
        return await fetch_all(
            conn,
            "SELECT * FROM registrations WHERE participant_id = ? ORDER BY created_at DESC",
            (participant_id,),
        )
    finally:
        await conn.close()


async def get_registration(db_path: str, registration_id: str, participant_id: str):
    conn = await connect(db_path)
    try:
        return await fetch_one(
            conn,
            "SELECT * FROM registrations WHERE id = ? AND participant_id = ?",
            (registration_id, participant_id),
        )
    finally:
        await conn.close()


async def get_registration_any(db_path: str, registration_id: str):
    conn = await connect(db_path)
    try:
        return await fetch_one(conn, "SELECT * FROM registrations WHERE id = ?", (registration_id,))
    finally:
        await conn.close()


async def list_timeline(db_path: str, registration_id: str):
    conn = await connect(db_path)
    try:
        return await fetch_all(
            conn,
            "SELECT * FROM timeline WHERE transaction_id = ? ORDER BY recorded_at, aggregate_version",
            (registration_id,),
        )
    finally:
        await conn.close()
