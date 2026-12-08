"""Akses SQLite untuk Aplikasi B (source of truth sesi + registrasi + attendance)."""

from contextlib import asynccontextmanager
from pathlib import Path

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    speaker TEXT NOT NULL,
    room TEXT NOT NULL,
    starts_at TEXT NOT NULL,
    ends_at TEXT NOT NULL,
    capacity INTEGER NOT NULL CHECK (capacity > 0),
    status TEXT NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'CLOSED'))
);

CREATE TABLE IF NOT EXISTS registrations (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    participant_name TEXT NOT NULL,
    participant_email TEXT NOT NULL,
    seats INTEGER NOT NULL CHECK (seats > 0),
    status TEXT NOT NULL CHECK (status IN ('REGISTERED', 'REJECTED', 'ATTENDED')),
    reason TEXT,
    aggregate_version INTEGER NOT NULL DEFAULT 1,
    transaction_id TEXT NOT NULL,
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    attended_at TEXT,
    UNIQUE (transaction_id)
);

CREATE INDEX IF NOT EXISTS idx_registrations_session
    ON registrations (session_id, status);

CREATE TABLE IF NOT EXISTS inbox_messages (
    message_id TEXT PRIMARY KEY,
    message_type TEXT NOT NULL,
    transaction_id TEXT,
    attempts INTEGER NOT NULL DEFAULT 1,
    processed_at TEXT NOT NULL,
    result TEXT
);

CREATE TABLE IF NOT EXISTS outbox_events (
    event_id TEXT PRIMARY KEY,
    aggregate_type TEXT NOT NULL,
    aggregate_id TEXT NOT NULL,
    aggregate_version INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    schema_version INTEGER NOT NULL DEFAULT 1,
    payload TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'SENT', 'FAILED')),
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TEXT,
    last_error TEXT,
    created_at TEXT NOT NULL,
    sent_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_outbox_events_due
    ON outbox_events (status, next_attempt_at);

CREATE TABLE IF NOT EXISTS failed_messages (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    message_id TEXT,
    message_type TEXT,
    payload TEXT NOT NULL,
    reason TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    replayed_at TEXT
);

CREATE TABLE IF NOT EXISTS worker_control (
    id TEXT PRIMARY KEY CHECK (id = 'default'),
    paused INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
"""


async def connect(db_path: str) -> aiosqlite.Connection:
    conn = await aiosqlite.connect(db_path, isolation_level=None)
    conn.row_factory = aiosqlite.Row
    await conn.execute("PRAGMA foreign_keys = ON")
    await conn.execute("PRAGMA busy_timeout = 5000")
    return conn


async def init_db(db_path: str) -> None:
    Path(db_path).resolve().parent.mkdir(parents=True, exist_ok=True)
    conn = await connect(db_path)
    try:
        await conn.execute("PRAGMA journal_mode = WAL")
        await conn.executescript(SCHEMA)
        await conn.execute(
            "INSERT OR IGNORE INTO worker_control (id, paused, updated_at) VALUES ('default', 0, datetime('now'))"
        )
    finally:
        await conn.close()


@asynccontextmanager
async def transaction(db_path: str):
    conn = await connect(db_path)
    try:
        await conn.execute("BEGIN IMMEDIATE")
        yield conn
        await conn.commit()
    except BaseException:
        await conn.rollback()
        raise
    finally:
        await conn.close()


async def fetch_all(conn: aiosqlite.Connection, sql: str, params=()):
    async with conn.execute(sql, params) as cursor:
        return await cursor.fetchall()


async def fetch_one(conn: aiosqlite.Connection, sql: str, params=()):
    async with conn.execute(sql, params) as cursor:
        return await cursor.fetchone()
