import json

from app import outbox, store
from app.db import init_db


async def _create_base(db_path):
    return await outbox.create_pending_registration(
        db_path,
        registration_id="reg-1",
        participant_id="peserta",
        session_id="sesi-1",
        session_title="Workshop Dasar EAI",
        session_starts_at="2026-12-15T02:00:00Z",
        participant_name="Budi",
        participant_email="budi@example.com",
        seats=2,
        correlation_id="corr-1",
    )


async def test_create_pending_registration_and_outbox_atomically(tmp_path):
    db_path = str(tmp_path / "app_a.db")
    await init_db(db_path)

    envelope = await _create_base(db_path)

    registration = await store.get_registration(db_path, "reg-1", "peserta")
    assert registration["status"] == "PENDING"
    assert registration["aggregate_version"] == 0
    assert registration["seats"] == 2

    rows = await outbox.due_outbox_commands(db_path)
    assert len(rows) == 1
    payload = json.loads(rows[0]["payload"])
    assert payload == envelope
    assert payload["type"] == "RegisterParticipant"
    assert payload["schema_version"] == 1
    assert payload["transaction_id"] == "reg-1"
    assert payload["correlation_id"] == "corr-1"
    assert payload["data"]["registration_id"] == "reg-1"
    assert payload["data"]["seats"] == 2


async def test_publish_failure_retries_then_marks_registration_failed(tmp_path):
    db_path = str(tmp_path / "app_a.db")
    await init_db(db_path)
    await _create_base(db_path)
    rows = await outbox.due_outbox_commands(db_path)
    message_id = rows[0]["message_id"]

    first = await outbox.mark_publish_failure(db_path, message_id, "broker down", max_attempts=3)
    assert first["status"] == "PENDING"
    assert first["attempts"] == 1
    assert first["next_attempt_at"]

    second = await outbox.mark_publish_failure(db_path, message_id, "broker down", max_attempts=3)
    assert second["status"] == "PENDING"
    assert second["attempts"] == 2

    third = await outbox.mark_publish_failure(db_path, message_id, "broker down", max_attempts=3)
    assert third["status"] == "FAILED"
    assert third["attempts"] == 3

    registration = await store.get_registration(db_path, "reg-1", "peserta")
    assert registration["status"] == "FAILED"
    assert "retry habis" in registration["reason"]

    timeline = await store.list_timeline(db_path, "reg-1")
    assert timeline[-1]["status"] == "FAILED"


async def test_failed_outbox_can_be_reset_manually(tmp_path):
    db_path = str(tmp_path / "app_a.db")
    await init_db(db_path)
    await _create_base(db_path)
    rows = await outbox.due_outbox_commands(db_path)
    message_id = rows[0]["message_id"]
    await outbox.mark_publish_failure(db_path, message_id, "down", max_attempts=1)

    assert await outbox.reset_failed_outbox(db_path, message_id) is True
    due = await outbox.due_outbox_commands(db_path)
    assert len(due) == 1
    registration = await store.get_registration(db_path, "reg-1", "peserta")
    assert registration["status"] == "PENDING"


def test_retry_delay_is_bounded():
    assert outbox.retry_delay_seconds(0) == 1
    assert outbox.retry_delay_seconds(2) == 4
    assert outbox.retry_delay_seconds(10) == 60
