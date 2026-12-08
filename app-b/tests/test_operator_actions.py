import pytest

from app import repository, service
from tests.test_register_command import make_command, prepare_db


async def test_operator_marks_attendance_and_bumps_version(tmp_path):
    db_path = await prepare_db(tmp_path)
    await service.handle_register_participant(db_path, make_command(seats=1))

    updated = await service.operator_change_status(
        db_path,
        registration_id="trx-1",
        action="attend",
        reason=None,
        actor="operator",
    )

    assert updated["status"] == "ATTENDED"
    assert updated["aggregate_version"] == 2
    assert updated["attended_at"] is not None

    events = await repository.list_registration_events(db_path, "trx-1")
    assert [event["aggregate_version"] for event in events] == [1, 2]
    assert events[1]["payload"]["data"]["previous_status"] == "REGISTERED"
    assert events[1]["payload"]["data"]["changed_by"] == "operator"
    assert events[1]["payload"]["data"]["status"] == "ATTENDED"


async def test_operator_cannot_mark_attendance_twice(tmp_path):
    db_path = await prepare_db(tmp_path)
    await service.handle_register_participant(db_path, make_command(seats=1))
    await service.operator_change_status(
        db_path, registration_id="trx-1", action="attend", reason=None, actor="operator"
    )

    with pytest.raises(service.InvalidTransition):
        await service.operator_change_status(
            db_path, registration_id="trx-1", action="attend", reason=None, actor="operator"
        )


async def test_operator_rejects_registered_participant(tmp_path):
    db_path = await prepare_db(tmp_path)
    await service.handle_register_participant(db_path, make_command(seats=1))

    updated = await service.operator_change_status(
        db_path,
        registration_id="trx-1",
        action="reject",
        reason="data tidak valid",
        actor="operator",
    )

    assert updated["status"] == "REJECTED"
    assert updated["reason"] == "data tidak valid"
    events = await repository.list_registration_events(db_path, "trx-1")
    assert events[-1]["payload"]["data"]["status"] == "REJECTED"
    assert events[-1]["payload"]["data"]["reason"] == "data tidak valid"


async def test_operator_cannot_modify_rejected_registration(tmp_path):
    db_path = await prepare_db(tmp_path)
    await service.handle_register_participant(
        db_path, make_command(transaction_id="trx-full", seats=2)
    )
    rejected = await service.handle_register_participant(
        db_path, make_command(message_id="msg-2", transaction_id="trx-2", seats=1)
    )
    assert rejected["status"] == "REJECTED"

    with pytest.raises(service.InvalidTransition):
        await service.operator_change_status(
            db_path, registration_id="trx-2", action="attend", reason=None, actor="operator"
        )


async def test_operator_action_for_unknown_registration_raises_lookup(tmp_path):
    db_path = await prepare_db(tmp_path)
    with pytest.raises(LookupError):
        await service.operator_change_status(
            db_path, registration_id="tidak-ada", action="attend", reason=None, actor="operator"
        )
