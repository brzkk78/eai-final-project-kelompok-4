import hmac
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from . import messaging, repository, service
from .auth import create_token, verify_token
from .config import Settings
from .timeutil import utc_now


class LoginRequest(BaseModel):
    username: str
    password: str


class RejectRequest(BaseModel):
    reason: str | None = None


class SessionCreate(BaseModel):
    title: str = Field(min_length=3, max_length=140)
    speaker: str = Field(min_length=2, max_length=120)
    room: str = Field(min_length=1, max_length=60)
    starts_at: datetime
    ends_at: datetime
    capacity: int = Field(ge=1, le=500)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _iso_z(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def _operator_dependency(settings: Settings):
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
        if payload.get("role") != "operator":
            raise HTTPException(
                status_code=403,
                detail={"code": "forbidden", "message": "Endpoint ini hanya untuk operator"},
            )
        return payload

    return dependency


def _service_dependency(settings: Settings):
    async def dependency(x_service_token: str | None = Header(default=None)) -> None:
        if not x_service_token or not hmac.compare_digest(
            x_service_token.encode("utf-8"), settings.service_token.encode("utf-8")
        ):
            raise HTTPException(
                status_code=401,
                detail={"code": "unauthorized", "message": "Service token tidak valid"},
            )

    return dependency


def build_router(settings: Settings) -> APIRouter:
    router = APIRouter()
    require_operator = _operator_dependency(settings)
    require_service = _service_dependency(settings)

    @router.get("/healthz")
    async def healthz():
        return {"status": "ok", "app": "app-b", "time": utc_now()}

    @router.post("/api/login")
    async def login(body: LoginRequest):
        valid = hmac.compare_digest(
            body.username.encode("utf-8"), settings.operator_user.encode("utf-8")
        ) and hmac.compare_digest(
            body.password.encode("utf-8"), settings.operator_password.encode("utf-8")
        )
        if not valid:
            raise HTTPException(
                status_code=401,
                detail={"code": "invalid_credentials", "message": "Username atau password salah"},
            )
        token = create_token(settings.auth_secret, settings.operator_user, "operator")
        return {
            "access_token": token,
            "token_type": "bearer",
            "role": "operator",
            "display_name": settings.operator_display_name,
        }

    # --- Kontrak REST untuk Aplikasi A ---
    @router.get("/v1/sessions", dependencies=[Depends(require_service)])
    async def v1_sessions():
        return {"items": await repository.list_sessions(settings.db_path)}

    # --- Endpoint operator ---
    @router.get("/api/sessions")
    async def api_sessions(user=Depends(require_operator)):
        return {"items": await repository.list_sessions(settings.db_path)}

    @router.post("/api/sessions", status_code=201)
    async def create_session(body: SessionCreate, user=Depends(require_operator)):
        starts_at = _as_utc(body.starts_at)
        ends_at = _as_utc(body.ends_at)
        if ends_at <= starts_at:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "invalid_time_range",
                    "message": "Waktu selesai harus setelah waktu mulai",
                },
            )
        return await repository.create_session(
            settings.db_path,
            title=body.title.strip(),
            speaker=body.speaker.strip(),
            room=body.room.strip(),
            starts_at=_iso_z(starts_at),
            ends_at=_iso_z(ends_at),
            capacity=body.capacity,
        )

    @router.get("/api/sessions/{session_id}/attendance")
    async def session_attendance(session_id: str, user=Depends(require_operator)):
        session = await repository.get_session(settings.db_path, session_id)
        if session is None:
            raise HTTPException(
                status_code=404, detail={"code": "not_found", "message": "Sesi tidak ditemukan"}
            )
        items = await repository.list_registrations(settings.db_path, session_id=session_id)
        return {"session": session, "items": items}

    @router.get("/api/queue")
    async def queue(status: str | None = None, session_id: str | None = None, user=Depends(require_operator)):
        items = await repository.list_registrations(settings.db_path, status=status, session_id=session_id)
        return {"items": items}

    @router.get("/api/registrations/{registration_id}")
    async def registration_detail(registration_id: str, user=Depends(require_operator)):
        registration = await repository.get_registration(settings.db_path, registration_id)
        if registration is None:
            raise HTTPException(
                status_code=404, detail={"code": "not_found", "message": "Registrasi tidak ditemukan"}
            )
        events = await repository.list_registration_events(settings.db_path, registration_id)
        return {"registration": registration, "events": events}

    @router.post("/api/registrations/{registration_id}/attend")
    async def attend(registration_id: str, user=Depends(require_operator)):
        try:
            await service.operator_change_status(
                settings.db_path,
                registration_id=registration_id,
                action="attend",
                reason=None,
                actor=user["sub"],
            )
        except LookupError as exc:
            raise HTTPException(404, detail={"code": "not_found", "message": str(exc)}) from exc
        except service.InvalidTransition as exc:
            raise HTTPException(409, detail={"code": "invalid_transition", "message": str(exc)}) from exc
        registration = await repository.get_registration(settings.db_path, registration_id)
        return {"registration": registration}

    @router.post("/api/registrations/{registration_id}/reject")
    async def reject(
        registration_id: str,
        body: RejectRequest,
        user=Depends(require_operator),
    ):
        try:
            await service.operator_change_status(
                settings.db_path,
                registration_id=registration_id,
                action="reject",
                reason=body.reason,
                actor=user["sub"],
            )
        except LookupError as exc:
            raise HTTPException(404, detail={"code": "not_found", "message": str(exc)}) from exc
        except service.InvalidTransition as exc:
            raise HTTPException(409, detail={"code": "invalid_transition", "message": str(exc)}) from exc
        registration = await repository.get_registration(settings.db_path, registration_id)
        return {"registration": registration}

    @router.get("/api/summary")
    async def summary(user=Depends(require_operator)):
        return await repository.summary(settings.db_path)

    @router.get("/api/worker/status")
    async def worker_status(user=Depends(require_operator)):
        return await repository.worker_status(settings.db_path)

    @router.post("/api/worker/pause")
    async def pause_worker(user=Depends(require_operator)):
        await service.set_worker_paused(settings.db_path, True)
        return await repository.worker_status(settings.db_path)

    @router.post("/api/worker/resume")
    async def resume_worker(user=Depends(require_operator)):
        await service.set_worker_paused(settings.db_path, False)
        return await repository.worker_status(settings.db_path)

    @router.get("/api/failed")
    async def failed_messages(user=Depends(require_operator)):
        rows = await repository.list_failed_messages(settings.db_path)
        return {"items": [dict(row) for row in rows]}

    @router.post("/api/failed/{failed_id}/replay")
    async def replay_failed(failed_id: str, user=Depends(require_operator)):
        row = await repository.get_failed_message(settings.db_path, failed_id)
        if row is None:
            raise HTTPException(
                status_code=404, detail={"code": "not_found", "message": "Pesan gagal tidak ditemukan"}
            )
        if row["replayed_at"]:
            raise HTTPException(
                status_code=409,
                detail={"code": "already_replayed", "message": "Pesan sudah pernah di-replay"},
            )
        try:
            await messaging.publish_raw(
                settings,
                row["payload"],
                message_id=row["message_id"],
            )
        except Exception as exc:
            raise HTTPException(
                status_code=503,
                detail={"code": "publish_failed", "message": f"Gagal menerbitkan ulang: {exc}"},
            ) from exc
        await repository.mark_failed_message_replayed(settings.db_path, failed_id)
        return {"status": "replayed", "failed_id": failed_id}

    @router.get("/api/outbox")
    async def failed_outbox(user=Depends(require_operator)):
        rows = await repository.list_failed_outbox_events(settings.db_path)
        return {"items": [dict(row) for row in rows]}

    @router.post("/api/outbox/{event_id}/retry")
    async def retry_outbox(event_id: str, user=Depends(require_operator)):
        ok = await repository.retry_outbox_event(settings.db_path, event_id)
        if not ok:
            raise HTTPException(
                status_code=404,
                detail={"code": "not_found", "message": "Event outbox tidak ditemukan"},
            )
        return {"status": "PENDING", "event_id": event_id}

    return router
