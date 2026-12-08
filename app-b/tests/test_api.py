import pathlib

from fastapi.testclient import TestClient

from app import auth
from app.config import Settings
from app.main import create_app

STATIC_DIR = pathlib.Path(__file__).resolve().parents[1] / "static"


def make_settings(tmp_path):
    return Settings(
        db_path=str(tmp_path / "app_b.db"),
        static_dir=str(STATIC_DIR),
        auth_secret="test-secret",
        service_token="svc-token",
        operator_user="operator",
        operator_password="rahasia",
    )


def test_login_and_service_token_guards(tmp_path):
    settings = make_settings(tmp_path)
    with TestClient(create_app(settings)) as client:
        assert client.get("/healthz").status_code == 200
        assert client.get("/api/queue").status_code == 401
        assert client.get("/v1/sessions").status_code == 401

        good_service = client.get("/v1/sessions", headers={"X-Service-Token": "svc-token"})
        assert good_service.status_code == 200
        assert good_service.json() == {"items": []}

        bad_service = client.get("/v1/sessions", headers={"X-Service-Token": "salah"})
        assert bad_service.status_code == 401

        bad_login = client.post("/api/login", json={"username": "operator", "password": "salah"})
        assert bad_login.status_code == 401

        login = client.post("/api/login", json={"username": "operator", "password": "rahasia"})
        assert login.status_code == 200
        body = login.json()
        assert body["role"] == "operator"

        headers = {"Authorization": f"Bearer {body['access_token']}"}
        assert client.get("/api/queue", headers=headers).status_code == 200
        assert client.get("/api/summary", headers=headers).status_code == 200


def test_participant_role_cannot_operate(tmp_path):
    settings = make_settings(tmp_path)
    token = auth.create_token(settings.auth_secret, "peserta", "participant")
    with TestClient(create_app(settings)) as client:
        response = client.get("/api/queue", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 403
