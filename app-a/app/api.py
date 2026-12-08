import hmac
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from . import grpc_client, outbox, store, upstream
from .auth import create_token, verify_token
from .config import Settings
from .timeutil import utc_now


class LoginRequest(BaseModel):
    username: str
    password: str


class RegistrationCreate(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    participant_name: str = Field(min_length=2, max_length=120)
    participant_email: str = Field(
        min_length=5,
        max_length=200,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
    )
    seats: int = Field(ge=1, le=4)


def _make_participant_dependency(settings: Settings):
    async def dependency(authorization: str | None = Header(default=None)) -> dict:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise HTTPException(
                status_code=401,
                detail={"code": "unauthorized", "message": "Token bearer diperlukan"},
            )
        payload = verify_token(settings.auth_secret, authorization.split(" ", 1)[1].strip())
        if payload is None:
            raise HTTPException(
                status_code=401,
                detail={"code": "invalid_token", "message": "Token tidak valid atau kedaluwarsa"},
            )
        if payload.get("role") != "participant":
            raise HTTPException(
                status_code=403,
                detail={"code": "forbidden", "message": "Endpoint ini hanya untuk peserta"},
            )
        return payload

    return dependency


def build_router(settings: Settings) -> APIRouter:
    router = APIRouter()
    require_participant = _make_participant_dependency(settings)

    @router.get("/healthz")
    async def healthz():
        return {"status": "ok", "app": "app-a", "time": utc_now()}

    @router.post("/api/login")
    async def login(body: LoginRequest):
        valid = hmac.compare_digest(
            body.username.encode("utf-8"), settings.participant_user.encode("utf-8")
        ) and hmac.compare_digest(
            body.password.encode("utf-8"), settings.participant_password.encode("utf-8")
        )
        if not valid:
            raise HTTPException(
                status_code=401,
                detail={"code": "invalid_credentials", "message": "Username atau password salah"},
            )
        token = create_token(settings.auth_secret, settings.participant_user, "participant")
        return {
            "access_token": token,
            "token_type": "bearer",
            "role": "participant",
            "display_name": settings.participant_display_name,
            "email": settings.participant_email,
        }

    @router.get("/api/sessions")
    async def list_sessions(user=Depends(require_participant)):
        try:
            items = await upstream.fetch_sessions(settings)
        except upstream.UpstreamTimeout as exc:
            raise HTTPException(
                status_code=503,
                detail={"code": "catalog_timeout", "message": str(exc)},
            ) from exc
        except upstream.UpstreamProtocolError as exc:
            raise HTTPException(
                status_code=502,
                detail={"code": "catalog_protocol_error", "message": str(exc)},
            ) from exc
        except upstream.UpstreamUnavailable as exc:
            raise HTTPException(
                status_code=503,
                detail={"code": "catalog_unavailable", "message": str(exc)},
            ) from exc
        return {"items": items}

    @router.post("/api/registrations", status_code=202)
    async def create_registration(
        body: RegistrationCreate,
        user=Depends(require_participant),
        x_correlation_id: str | None = Header(default=None),
    ):
        correlation_id = x_correlation_id or str(uuid4())
        try:
            capacity = await grpc_client.check_session_capacity(settings, body.session_id, body.seats)
        except grpc_client.GrpcUpstreamError as exc:
            if exc.code == "NOT_FOUND":
                status_code = 404
                code = "session_not_found"
            elif exc.code == "INVALID_ARGUMENT":
                status_code = 400
                code = "invalid_capacity_request"
            else:
                status_code = 503
                code = "capacity_check_unavailable"
            raise HTTPException(
                status_code=status_code,
                detail={
                    "code": code,
                    "message": f"Pengecekan kapasitas gagal ({exc.code}): {exc.message}",
                    "grpc_code": exc.code,
                },
            ) from exc

        if not capacity["available"]:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "capacity_unavailable",
                    "message": f"Kapasitas sesi tidak tersedia (sisa {capacity['remaining']} kursi)",
                    "remaining": capacity["remaining"],
                },
            )

        envelope = await outbox.create_pending_registration(
            settings.db_path,
            registration_id=str(uuid4()),
            participant_id=user["sub"],
            session_id=body.session_id,
            session_title=capacity["session_title"] or "(tanpa judul)",
            session_starts_at=capacity["starts_at"] or None,
            participant_name=body.participant_name,
            participant_email=body.participant_email,
            seats=body.seats,
            correlation_id=correlation_id,
        )
        return {
            "transaction_id": envelope["transaction_id"],
            "status": "PENDING",
            "correlation_id": envelope["correlation_id"],
            "message": "Pendaftaran masuk antrean dan menunggu diproses pengelola",
        }

    @router.get("/api/registrations")
    async def list_registrations(user=Depends(require_participant)):
        rows = await store.list_registrations(settings.db_path, user["sub"])
        return {"items": [_registration_dict(row) for row in rows]}

    @router.get("/api/registrations/{registration_id}")
    async def get_registration(registration_id: str, user=Depends(require_participant)):
        registration = await store.get_registration(settings.db_path, registration_id, user["sub"])
        if registration is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "not_found", "message": "Pendaftaran tidak ditemukan"},
            )
        timeline = await store.list_timeline(settings.db_path, registration_id)
        return {
            "registration": _registration_dict(registration),
            "timeline": [_timeline_dict(row) for row in timeline],
        }

    return router


def _registration_dict(row) -> dict:
    return {
        "id": row["id"],
        "session_id": row["session_id"],
        "session_title": row["session_title"],
        "session_starts_at": row["session_starts_at"],
        "participant_name": row["participant_name"],
        "participant_email": row["participant_email"],
        "seats": row["seats"],
        "status": row["status"],
        "reason": row["reason"],
        "aggregate_version": row["aggregate_version"],
        "correlation_id": row["correlation_id"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _timeline_dict(row) -> dict:
    return {
        "event_id": row["event_id"],
        "aggregate_version": row["aggregate_version"],
        "status": row["status"],
        "note": row["note"],
        "occurred_at": row["occurred_at"],
        "recorded_at": row["recorded_at"],
    }
