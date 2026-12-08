import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_STATIC_DIR = str(Path(__file__).resolve().parent.parent / "static")


def _env(name: str, default: str) -> str:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def _env_int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    db_path: str = "./data/app_b.db"
    api_port: int = 8001
    grpc_port: int = 50051
    service_token: str = "demo-service-token-change-me"
    auth_secret: str = "demo-auth-secret-change-me"
    operator_user: str = "operator"
    operator_password: str = "operator123"
    operator_display_name: str = "Petugas Workshop"
    rabbitmq_url: str = "amqp://guest:guest@localhost:5672/"
    command_exchange: str = "eai.commands"
    command_queue: str = "b.registration.commands"
    command_routing_key: str = "RegisterParticipant"
    kafka_bootstrap: str = "localhost:29092"
    event_topic: str = "registration.status.changed"
    max_publish_attempts: int = 5
    max_consumer_retries: int = 3
    static_dir: str = DEFAULT_STATIC_DIR

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            db_path=_env("B_DB_PATH", "./data/app_b.db"),
            api_port=_env_int("B_API_PORT", 8001),
            grpc_port=_env_int("B_GRPC_PORT", 50051),
            service_token=_env("SERVICE_TOKEN", "demo-service-token-change-me"),
            auth_secret=_env("AUTH_SECRET", "demo-auth-secret-change-me"),
            operator_user=_env("OPERATOR_USER", "operator"),
            operator_password=_env("OPERATOR_PASSWORD", "operator123"),
            operator_display_name=_env("OPERATOR_DISPLAY_NAME", "Petugas Workshop"),
            rabbitmq_url=_env("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/"),
            kafka_bootstrap=_env("KAFKA_BOOTSTRAP", "localhost:29092"),
            max_publish_attempts=_env_int("B_MAX_PUBLISH_ATTEMPTS", 5),
            max_consumer_retries=_env_int("B_MAX_CONSUMER_RETRIES", 3),
        )
