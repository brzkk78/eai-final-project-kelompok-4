import pytest

from app import repository, service
from app.db import init_db, transaction


async def prepare_db(tmp_path):
    db_path = str(tmp_path / "app_b.db")
    await init_db(db_path)
    async with transaction(db_path) as conn:
        await conn.execute(
            "INSERT INTO sessions (id, title, speaker, room, starts_at, ends_at, capacity, status) "
            "VALUES ('sesi-1', 'Workshop Dasar EAI', 'Pemateri A', 'Ruang 1', "
            "'2026-12-15T02:00:00Z', '2026-12-15T05:00:00Z', 2, 'OPEN')"
        )
        await conn.execute(
            "INSERT INTO sessions (id, title, speaker, room, starts_at, ends_at, capacity, status) "
            "VALUES ('sesi-closed', 'Workshop Ditutup', 'Pemateri B', 'Ruang 2', "
            "'2026-12-16T02:00:00Z', '2026-12-16T05:00:00Z', 5, 'CLOSED')"
        )
    return db_path


def make_command(
    *,
    message_id="msg-1",
    transaction_id="trx-1",
    session_id="sesi-1",
    seats=2,
    schema_version=1,
):
    return {
        "message_id": message_id,
        "type": "RegisterParticipant",
        "schema_version": schema_version,
        "correlation_id": "corr-1",
        "transaction_id": transaction_id,
        "occurred_at": "2026-12-08T10:00:00.000Z",
        "data": {
            "registration_id": transaction_id,
            "session_id": session_id,
            "participant_name": "Budi Santoso",
            "participant_email": "budi@example.com",
            "seats": seats,
        },
    }


async def test_command_within_capacity_is_registered(tmp_path):
    db_path = await prepare_db(tmp_path)

    result = await service.handle_register_participant(db_path, make_command(seats=2))

    assert result["duplicate"] is False
    assert result["status"] == "REGISTERED"
    assert result["remaining"] == 0

    registration = await repository.get_registration(db_path, "trx-1")
    assert registration["status"] == "REGISTERED"
    assert registration["aggregate_version"] == 1

    events = await repository.list_registration_events(db_path, "trx-1")
    assert len(events) == 1
    payload = events[0]["payload"]
    assert payload["type"] == "registration.status.changed"
    assert payload["aggregate_version"] == 1
    assert payload["data"]["status"] == "REGISTERED"
    assert payload["data"]["previous_status"] is None
    assert payload["data"]["seats"] == 2
    assert events[0]["status"] == "PENDING"

    snapshot = await repository.capacity_snapshot(db_path, "sesi-1")
    assert snapshot["used"] == 2
    assert snapshot["remaining"] == 0


async def test_command_exceeding_capacity_is_rejected(tmp_path):
    db_path = await prepare_db(tmp_path)
    await service.handle_register_participant(db_path, make_command(message_id="msg-a", transaction_id="trx-a", seats=2))

    result = await service.handle_register_participant(
        db_path, make_command(message_id="msg-b", transaction_id="trx-b", seats=1)
    )

    assert result["status"] == "REJECTED"
    assert "kapasitas penuh" in result["reason"]

    registration = await repository.get_registration(db_path, "trx-b")
    assert registration["status"] == "REJECTED"
    assert "kapasitas penuh" in registration["reason"]
    events = await repository.list_registration_events(db_path, "trx-b")
    assert events[0]["payload"]["data"]["status"] == "REJECTED"


async def test_duplicate_message_has_no_second_effect(tmp_path):
    db_path = await prepare_db(tmp_path)
    command = make_command(seats=1)

    first = await service.handle_register_participant(db_path, command)
    second = await service.handle_register_participant(db_path, command)

    assert first["duplicate"] is False
    assert second["duplicate"] is True

    queue = await repository.list_registrations(db_path)
    assert len(queue) == 1
    events = await repository.list_registration_events(db_path, "trx-1")
    assert len(events) == 1


async def test_closed_session_is_rejected(tmp_path):
    db_path = await prepare_db(tmp_path)
    result = await service.handle_register_participant(
        db_path, make_command(transaction_id="trx-closed", session_id="sesi-closed", seats=1)
    )
    assert result["status"] == "REJECTED"
    assert result["reason"] == "sesi ditutup"


async def test_unknown_session_is_rejected(tmp_path):
    db_path = await prepare_db(tmp_path)
    result = await service.handle_register_participant(
        db_path, make_command(transaction_id="trx-none", session_id="tidak-ada", seats=1)
    )
    assert result["status"] == "REJECTED"
    assert result["reason"] == "sesi tidak ditemukan"


async def test_invalid_command_contract_is_permanent_error(tmp_path):
    db_path = await prepare_db(tmp_path)
    with pytest.raises(service.PermanentCommandError):
        await service.handle_register_participant(db_path, make_command(schema_version=2))

    broken = make_command()
    broken["correlation_id"] = ""
    with pytest.raises(service.PermanentCommandError):
        await service.handle_register_participant(db_path, broken)
