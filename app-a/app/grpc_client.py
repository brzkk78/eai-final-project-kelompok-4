"""Klien gRPC unary A -> B (CheckSessionCapacity) dengan deadline."""

import grpc

from .config import Settings


class GrpcUpstreamError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


async def check_session_capacity(settings: Settings, session_id: str, seats: int) -> dict:
    # Import lazy agar modul ini bisa diuji tanpa stub hasil generate protoc.
    from .pb import capacity_pb2, capacity_pb2_grpc

    async with grpc.aio.insecure_channel(settings.grpc_target) as channel:
        stub = capacity_pb2_grpc.SessionServiceStub(channel)
        try:
            response = await stub.CheckSessionCapacity(
                capacity_pb2.CheckSessionCapacityRequest(session_id=session_id, seats=seats),
                timeout=settings.grpc_deadline,
                metadata=(("x-service-token", settings.service_token),),
            )
        except grpc.aio.AioRpcError as exc:
            raise GrpcUpstreamError(exc.code().name, exc.details() or "panggilan gRPC gagal") from exc

    return {
        "session_id": response.session_id,
        "session_title": response.session_title,
        "starts_at": response.starts_at,
        "ends_at": response.ends_at,
        "session_found": response.session_found,
        "available": response.available,
        "capacity": response.capacity,
        "used": response.used,
        "remaining": response.remaining,
    }
