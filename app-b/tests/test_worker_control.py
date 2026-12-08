from app import repository, service
from app.db import fetch_one
from app.timeutil import utc_now
from tests.test_register_command import prepare_db


async def test_worker_pause_flag_roundtrip(tmp_path):
    db_path = await prepare_db(tmp_path)
    assert await service.is_worker_paused(db_path) is False

    await service.set_worker_paused(db_path, True)
    assert await service.is_worker_paused(db_path) is True
    status = await repository.worker_status(db_path)
    assert status["paused"] is True

    await service.set_worker_paused(db_path, False)
    assert await service.is_worker_paused(db_path) is False


async def test_failed_command_is_stored_and_can_be_marked_replayed(tmp_path):
    db_path = await prepare_db(tmp_path)

    failed_id = await repository.record_failed_message(
        db_path,
        source="rabbitmq",
        message_id="msg-rusak",
        message_type="RegisterParticipant",
        payload="{not-json",
        reason="payload bukan JSON valid",
        attempts=1,
    )

    rows = await repository.list_failed_messages(db_path)
    assert len(rows) == 1
    assert rows[0]["id"] == failed_id
    assert rows[0]["reason"] == "payload bukan JSON valid"
    assert rows[0]["replayed_at"] is None

    await repository.mark_failed_message_replayed(db_path, failed_id)
    row = await repository.get_failed_message(db_path, failed_id)
    assert row["replayed_at"] is not None


async def test_outbox_event_failure_retries_then_failed(tmp_path):
    db_path = await prepare_db(tmp_path)
    await service.handle_register_participant(
        db_path,
        {
            "message_id": "msg-1",
            "type": "RegisterParticipant",
            "schema_version": 1,
            "correlation_id": "corr-1",
            "transaction_id": "trx-1",
            "occurred_at": utc_now(),
            "data": {
                "registration_id": "trx-1",
                "session_id": "sesi-1",
                "participant_name": "Budi",
                "participant_email": "budi@example.com",
                "seats": 1,
            },
        },
    )
    events = await repository.list_registration_events(db_path, "trx-1")
    event_id = events[0]["event_id"]

    first = await repository.mark_event_publish_failure(db_path, event_id, "kafka down", max_attempts=2)
    assert first["status"] == "PENDING"
    second = await repository.mark_event_publish_failure(db_path, event_id, "kafka down", max_attempts=2)
    assert second["status"] == "FAILED"

    failed = await repository.list_failed_outbox_events(db_path)
    assert len(failed) == 1
    assert failed[0]["event_id"] == event_id

    assert await repository.retry_outbox_event(db_path, event_id) is True
    # Reset kembali ke PENDING: dispatcher akan mengambilnya lagi.
    from app.db import connect

    conn = await connect(db_path)
    try:
        row = await fetch_one(conn, "SELECT status, attempts FROM outbox_events WHERE event_id = ?", (event_id,))
    finally:
        await conn.close()
    assert row["status"] == "PENDING"
    assert row["attempts"] == 0


async def test_retry_delay_is_bounded():
    assert repository.retry_delay_seconds(0) == 1
    assert repository.retry_delay_seconds(3) == 8
    assert repository.retry_delay_seconds(20) == 60
