"""Server gRPC B: CheckSessionCapacity (unary, service-token metadata)."""

import hmac
import logging

import grpc

from . import repository
from .config import Settings
from .pb import capacity_pb2, capacity_pb2_grpc

log = logging.getLogger("app-b.grpc")


class SessionServiceServicer(capacity_pb2_grpc.SessionServiceServicer):
    def __init__(self, settings: Settings):
        self.settings = settings

    async def CheckSessionCapacity(self, request, context):
        metadata = dict(context.invocation_metadata())
        token = metadata.get("x-service-token", "")
        if not token or not hmac.compare_digest(
            token.encode("utf-8"), self.settings.service_token.encode("utf-8")
        ):
            await context.abort(grpc.StatusCode.UNAUTHENTICATED, "service token tidak valid")
        if request.seats <= 0:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, "seats harus >= 1")

        snapshot = await repository.capacity_snapshot(self.settings.db_path, request.session_id)
        if snapshot is None:
            await context.abort(grpc.StatusCode.NOT_FOUND, "sesi tidak ditemukan")

        available = snapshot["status"] == "OPEN" and snapshot["remaining"] >= request.seats
        return capacity_pb2.CheckSessionCapacityResponse(
            session_id=snapshot["session_id"],
            session_found=True,
            available=available,
            capacity=snapshot["capacity"],
            used=snapshot["used"],
            remaining=snapshot["remaining"],
            session_title=snapshot["session_title"],
            starts_at=snapshot["starts_at"],
            ends_at=snapshot["ends_at"],
        )


def build_server(settings: Settings):
    server = grpc.aio.server()
    capacity_pb2_grpc.add_SessionServiceServicer_to_server(SessionServiceServicer(settings), server)
    server.add_insecure_port(f"[::]:{settings.grpc_port}")
    return server
