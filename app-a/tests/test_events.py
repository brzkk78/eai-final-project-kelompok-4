import pytest

from app import events, outbox, store
from app.db import init_db


async def _prepare(tmp_path):
    db_path = str(tmp_path / "app_a.db")
    await init_db(db_path)
    await outbox.create_pending_registration(
        db_path,
        registration_id="reg-1",
        participant_id="peserta",
        session_id="sesi-1",
        session_title="Workshop Dasar EAI",
        session_starts_at="2026-12-15T02:00:00Z",
        participant_name="Budi",
        participant_email="budi@example.com",
        seats=1,
        correlation_id="corr-1",
    )
    return db_path


def make_event(event_id="evt-1", version=1, status="REGISTERED", transaction_id="reg-1"):
    return {
        "event_id": event_id,
        "type": "registration.status.changed",
        "schema_version": 1,
        "correlation_id": "corr-1",
        "transaction_id": transaction_id,
        "occurred_at": "2026-12-08T10:00:00.000Z",
        "aggregate_id": transaction_id,
        "aggregate_version": version,
        "data": {"status": status, "reason": None, "seats": 1},
    }


async def test_event_applies_and_updates_timeline(tmp_path):
    db_path = await _prepare(tmp_path)

    outcome = await events.apply_event(db_path, make_event(status="REGISTERED"))
    assert outcome == "applied"

    registration = await store.get_registration(db_path, "reg-1", "peserta")
    assert registration["status"] == "REGISTERED"
    assert registration["aggregate_version"] == 1

    timeline = await store.list_timeline(db_path, "reg-1")
    assert len(timeline) == 1
    assert timeline[0]["status"] == "REGISTERED"


async def test_duplicate_event_is_ignored(tmp_path):
    db_path = await _prepare(tmp_path)
    event = make_event(event_id="evt-1")

    assert await events.apply_event(db_path, event) == "applied"
    assert await events.apply_event(db_path, event) == "duplicate"

    timeline = await store.list_timeline(db_path, "reg-1")
    assert len(timeline) == 1
    registration = await store.get_registration(db_path, "reg-1", "peserta")
    assert registration["aggregate_version"] == 1


async def test_stale_version_cannot_overwrite_newer_state(tmp_path):
    db_path = await _prepare(tmp_path)
    await events.apply_event(db_path, make_event(event_id="evt-1", version=1, status="REGISTERED"))

    stale = make_event(event_id="evt-old", version=1, status="REJECTED")
    assert await events.apply_event(db_path, stale) == "stale"

    registration = await store.get_registration(db_path, "reg-1", "peserta")
    assert registration["status"] == "REGISTERED"
    assert registration["aggregate_version"] == 1

    newer = make_event(event_id="evt-2", version=2, status="ATTENDED")
    assert await events.apply_event(db_path, newer) == "applied"
    registration = await store.get_registration(db_path, "reg-1", "peserta")
    assert registration["status"] == "ATTENDED"
    assert registration["aggregate_version"] == 2

    timeline = await store.list_timeline(db_path, "reg-1")
    assert [row["status"] for row in timeline] == ["REGISTERED", "ATTENDED"]


async def test_event_for_unknown_transaction_is_ignored(tmp_path):
    db_path = await _prepare(tmp_path)
    event = make_event(event_id="evt-x", transaction_id="tidak-ada")
    assert await events.apply_event(db_path, event) == "unknown_transaction"
    registration = await store.get_registration(db_path, "reg-1", "peserta")
    assert registration["status"] == "PENDING"


async def test_invalid_event_is_rejected(tmp_path):
    db_path = await _prepare(tmp_path)

    missing = make_event()
    missing.pop("transaction_id")
    with pytest.raises(events.InvalidEvent):
        await events.apply_event(db_path, missing)

    bad_schema = make_event()
    bad_schema["schema_version"] = 99
    with pytest.raises(events.InvalidEvent):
        await events.apply_event(db_path, bad_schema)

    bad_status = make_event()
    bad_status["data"]["status"] = "UNKNOWN"
    with pytest.raises(events.InvalidEvent):
        await events.apply_event(db_path, bad_status)
