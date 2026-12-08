"""Data sintetis awal Aplikasi B (dijalankan otomatis oleh entrypoint Docker)."""

import asyncio
import json

from app.config import Settings
from app.db import fetch_one, init_db, transaction
from app.events import build_registration_event
from app.timeutil import utc_now

SESSIONS = [
    ("sesi-01", "Workshop Dasar Event-Driven Architecture", "Dr. Sari Wulandari", "Lab A-201", "2026-12-15T02:00:00Z", "2026-12-15T05:00:00Z", 30),
    ("sesi-02", "Praktik RabbitMQ: Command dan Retry", "Rizky Pratama, M.T.", "Lab A-305", "2026-12-15T06:00:00Z", "2026-12-15T09:00:00Z", 24),
    ("sesi-03", "Kafka untuk Read Model dan Replay", "Nadia Putri, M.Kom.", "Lab B-102", "2026-12-16T02:00:00Z", "2026-12-16T05:00:00Z", 20),
    ("sesi-04", "gRPC dan Kontrak Layanan", "Agus Setiawan, M.T.", "Lab B-204", "2026-12-16T06:00:00Z", "2026-12-16T08:30:00Z", 16),
    ("sesi-05", "Outbox, Inbox, dan Idempotensi", "Dewi Lestari, M.Kom.", "Lab C-101", "2026-12-17T02:00:00Z", "2026-12-17T05:00:00Z", 12),
    ("sesi-06", "Demo Akhir dan Penilaian Arsitektur", "Tim Dosen EAI", "Auditorium", "2026-12-18T01:00:00Z", "2026-12-18T04:00:00Z", 40),
]

SEED_REGISTRATIONS = [
    ("seed-trx-01", "sesi-01", "Ayu Lestari", "ayu@example.com", 1, "ATTENDED", "2026-12-01T03:10:00.000Z"),
    ("seed-trx-02", "sesi-01", "Bagas Pratama", "bagas@example.com", 2, "ATTENDED", "2026-12-01T04:15:00.000Z"),
    ("seed-trx-03", "sesi-01", "Citra Dewi", "citra@example.com", 1, "REGISTERED", "2026-12-02T02:40:00.000Z"),
    ("seed-trx-04", "sesi-02", "Dimas Saputra", "dimas@example.com", 1, "REGISTERED", "2026-12-02T07:05:00.000Z"),
    ("seed-trx-05", "sesi-03", "Eka Maharani", "eka@example.com", 2, "REGISTERED", "2026-12-03T01:30:00.000Z"),
    ("seed-trx-06", "sesi-04", "Fajar Nugroho", "fajar@example.com", 1, "REJECTED", "2026-12-03T05:20:00.000Z"),
]


async def seed(settings: Settings) -> None:
    await init_db(settings.db_path)
    now = utc_now()

    async with transaction(settings.db_path) as conn:
        existing = await fetch_one(conn, "SELECT COUNT(*) AS total FROM sessions")
        if int(existing["total"]) > 0:
            print("seed dilewati: data sesi sudah ada")
            return

        await conn.executemany(
            "INSERT INTO sessions (id, title, speaker, room, starts_at, ends_at, capacity, status) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 'OPEN')",
            SESSIONS,
        )

        for trx_id, session_id, name, email, seats, status, created_at in SEED_REGISTRATIONS:
            reason = "kapasitas latihan sudah penuh" if status == "REJECTED" else None
            attended_at = "2026-12-15T02:30:00.000Z" if status == "ATTENDED" else None
            version = 2 if status != "REGISTERED" else 1
            await conn.execute(
                """
                INSERT INTO registrations (
                    id, session_id, participant_name, participant_email, seats, status, reason,
                    aggregate_version, transaction_id, correlation_id, created_at, updated_at, attended_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trx_id,
                    session_id,
                    name,
                    email,
                    seats,
                    status,
                    reason,
                    version,
                    trx_id,
                    f"corr-{trx_id}",
                    created_at,
                    created_at,
                    attended_at,
                ),
            )

            first = dict(
                id=trx_id,
                session_id=session_id,
                participant_name=name,
                participant_email=email,
                seats=seats,
                status="REGISTERED",
                reason=None,
                aggregate_version=1,
                transaction_id=trx_id,
                correlation_id=f"corr-{trx_id}",
                attended_at=None,
            )
            event = build_registration_event(
                first, previous_status=None, changed_by="system", occurred_at=created_at
            )
            await _insert_sent_event(conn, event, created_at)

            if status != "REGISTERED":
                second = dict(first)
                second.update(
                    status=status,
                    reason=reason,
                    aggregate_version=version,
                    attended_at=attended_at,
                )
                event2 = build_registration_event(
                    second,
                    previous_status="REGISTERED",
                    changed_by="operator",
                    occurred_at=attended_at or created_at,
                )
                await _insert_sent_event(conn, event2, attended_at or created_at)

    print("seed selesai: 6 sesi + 6 registrasi")


async def _insert_sent_event(conn, event: dict, created_at: str) -> None:
    await conn.execute(
        """
        INSERT INTO outbox_events (
            event_id, aggregate_type, aggregate_id, aggregate_version, event_type,
            schema_version, payload, status, attempts, next_attempt_at, last_error, created_at, sent_at
        ) VALUES (?, 'registration', ?, ?, ?, 1, ?, 'SENT', 1, NULL, NULL, ?, ?)
        """,
        (
            event["event_id"],
            event["aggregate_id"],
            event["aggregate_version"],
            event["type"],
            json.dumps(event, ensure_ascii=False),
            created_at,
            created_at,
        ),
    )


def main() -> None:
    asyncio.run(seed(Settings.from_env()))


if __name__ == "__main__":
    main()
