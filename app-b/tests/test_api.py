import pathlib

from fastapi.testclient import TestClient

from app import auth
from app.config import Settings
from app.main import create_app

STATIC_DIR = pathlib.Path(__file__).resolve().parents[2] / "web-b"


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


SESSION_PAYLOAD = {
    "title": "Workshop Baru",
    "speaker": "Pemateri C",
    "room": "Lab D-101",
    "starts_at": "2026-12-20T02:00:00Z",
    "ends_at": "2026-12-20T04:00:00Z",
    "capacity": 10,
}


def _operator_headers(client):
    login = client.post("/api/login", json={"username": "operator", "password": "rahasia"})
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def test_operator_can_create_session(tmp_path):
    settings = make_settings(tmp_path)
    with TestClient(create_app(settings)) as client:
        headers = _operator_headers(client)
        response = client.post("/api/sessions", headers=headers, json=SESSION_PAYLOAD)
        assert response.status_code == 201
        body = response.json()
        assert body["id"].startswith("sesi-")
        assert body["status"] == "OPEN"
        assert body["capacity"] == 10
        assert body["remaining_seats"] == 10

        listed = client.get("/api/sessions", headers=headers).json()["items"]
        assert any(item["id"] == body["id"] for item in listed)

        service_view = client.get("/v1/sessions", headers={"X-Service-Token": "svc-token"})
        assert any(item["id"] == body["id"] for item in service_view.json()["items"])


def test_create_session_requires_operator_and_valid_range(tmp_path):
    settings = make_settings(tmp_path)
    participant = auth.create_token(settings.auth_secret, "peserta", "participant")
    with TestClient(create_app(settings)) as client:
        anonymous = client.post("/api/sessions", json=SESSION_PAYLOAD)
        assert anonymous.status_code == 401

        forbidden = client.post(
            "/api/sessions",
            headers={"Authorization": f"Bearer {participant}"},
            json=SESSION_PAYLOAD,
        )
        assert forbidden.status_code == 403

        headers = _operator_headers(client)
        reversed_range = dict(SESSION_PAYLOAD, ends_at="2026-12-20T01:00:00Z")
        invalid = client.post("/api/sessions", headers=headers, json=reversed_range)
        assert invalid.status_code == 400
        assert invalid.json()["detail"]["code"] == "invalid_time_range"

        bad_capacity = client.post(
            "/api/sessions", headers=headers, json=dict(SESSION_PAYLOAD, capacity=0)
        )
        assert bad_capacity.status_code == 422

