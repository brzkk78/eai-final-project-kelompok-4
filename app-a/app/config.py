import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_STATIC_DIR = str(Path(__file__).resolve().parent.parent / "static")


def _env(name: str, default: str) -> str:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def _env_float(name: str, default: float) -> float:
    try:
        return float(_env(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    db_path: str = "./data/app_a.db"
    b_base_url: str = "http://localhost:8001"
    grpc_target: str = "localhost:50051"
    service_token: str = "demo-service-token-change-me"
    auth_secret: str = "demo-auth-secret-change-me"
    participant_user: str = "peserta"
    participant_password: str = "peserta123"
    participant_display_name: str = "Peserta Demo"
    participant_email: str = "peserta@example.com"
    rabbitmq_url: str = "amqp://guest:guest@localhost:5672/"
    command_exchange: str = "eai.commands"
    command_queue: str = "b.registration.commands"
    command_routing_key: str = "RegisterParticipant"
    kafka_bootstrap: str = "localhost:29092"
    event_topic: str = "registration.status.changed"
    consumer_group: str = "app-a-registration-readmodel"
    rest_timeout: float = 2.0
    grpc_deadline: float = 1.5
    max_publish_attempts: int = 5
    static_dir: str = DEFAULT_STATIC_DIR

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            db_path=_env("A_DB_PATH", "./data/app_a.db"),
            b_base_url=_env("B_BASE_URL", "http://localhost:8001"),
            grpc_target=_env("B_GRPC_TARGET", "localhost:50051"),
            service_token=_env("SERVICE_TOKEN", "demo-service-token-change-me"),
            auth_secret=_env("AUTH_SECRET", "demo-auth-secret-change-me"),
            participant_user=_env("PARTICIPANT_USER", "peserta"),
            participant_password=_env("PARTICIPANT_PASSWORD", "peserta123"),
            participant_display_name=_env("PARTICIPANT_DISPLAY_NAME", "Peserta Demo"),
            participant_email=_env("PARTICIPANT_EMAIL", "peserta@example.com"),
            rabbitmq_url=_env("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/"),
            kafka_bootstrap=_env("KAFKA_BOOTSTRAP", "localhost:29092"),
            consumer_group=_env("A_CONSUMER_GROUP", "app-a-registration-readmodel"),
            rest_timeout=_env_float("REST_TIMEOUT_SECONDS", 2.0),
            grpc_deadline=_env_float("GRPC_DEADLINE_SECONDS", 1.5),
            max_publish_attempts=int(_env("A_MAX_PUBLISH_ATTEMPTS", "5")),
        )
