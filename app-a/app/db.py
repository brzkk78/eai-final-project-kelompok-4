"""Akses SQLite untuk Aplikasi A (source of command/outbox + read model dari Kafka)."""

from contextlib import asynccontextmanager
from pathlib import Path

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS registrations (
    id TEXT PRIMARY KEY,
    participant_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    session_title TEXT NOT NULL,
    session_starts_at TEXT,
    participant_name TEXT NOT NULL,
    participant_email TEXT NOT NULL,
    seats INTEGER NOT NULL CHECK (seats > 0),
    status TEXT NOT NULL CHECK (status IN ('PENDING', 'REGISTERED', 'REJECTED', 'ATTENDED', 'FAILED')),
    reason TEXT,
    aggregate_version INTEGER NOT NULL DEFAULT 0,
    correlation_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_registrations_participant
    ON registrations (participant_id, created_at DESC);

CREATE TABLE IF NOT EXISTS outbox_commands (
    message_id TEXT PRIMARY KEY,
    transaction_id TEXT NOT NULL,
    command_type TEXT NOT NULL,
    payload TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'SENT', 'FAILED')),
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TEXT,
    last_error TEXT,
    created_at TEXT NOT NULL,
    sent_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_outbox_commands_due
    ON outbox_commands (status, next_attempt_at);

CREATE TABLE IF NOT EXISTS processed_events (
    event_id TEXT PRIMARY KEY,
    transaction_id TEXT,
    aggregate_version INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    status TEXT NOT NULL,
    processed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS timeline (
    event_id TEXT PRIMARY KEY,
    transaction_id TEXT NOT NULL,
    aggregate_version INTEGER NOT NULL,
    status TEXT NOT NULL,
    note TEXT,
    occurred_at TEXT NOT NULL,
    recorded_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_timeline_transaction
    ON timeline (transaction_id, recorded_at);

CREATE TABLE IF NOT EXISTS replay_events (
    event_id TEXT PRIMARY KEY,
    transaction_id TEXT,
    status TEXT,
    aggregate_version INTEGER,
    occurred_at TEXT,
    replayed_at TEXT NOT NULL
);
"""


async def connect(db_path: str) -> aiosqlite.Connection:
    # isolation_level=None -> transaksi dikelola eksplisit (BEGIN IMMEDIATE).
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
