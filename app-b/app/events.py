"""Kontrak event B -> Kafka -> A."""

from uuid import uuid4

EVENT_TYPE = "registration.status.changed"
SCHEMA_VERSION = 1


def build_registration_event(
    registration,
    *,
    previous_status: str | None,
    changed_by: str,
    occurred_at: str,
) -> dict:
    return {
        "event_id": str(uuid4()),
        "type": EVENT_TYPE,
        "schema_version": SCHEMA_VERSION,
        "correlation_id": registration["correlation_id"],
        "transaction_id": registration["transaction_id"],
        "occurred_at": occurred_at,
        "aggregate_type": "registration",
        "aggregate_id": registration["id"],
        "aggregate_version": int(registration["aggregate_version"]),
        "data": {
            "registration_id": registration["id"],
            "session_id": registration["session_id"],
            "status": registration["status"],
            "previous_status": previous_status,
            "reason": registration["reason"],
            "seats": int(registration["seats"]),
            "participant_name": registration["participant_name"],
            "participant_email": registration["participant_email"],
            "attended_at": registration["attended_at"],
            "changed_by": changed_by,
        },
    }
