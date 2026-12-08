import pathlib

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

STATIC_DIR = pathlib.Path(__file__).resolve().parents[1] / "static"


def make_settings(tmp_path):
    return Settings(
        db_path=str(tmp_path / "app_a.db"),
        static_dir=str(STATIC_DIR),
        auth_secret="test-secret",
        participant_user="peserta",
        participant_password="rahasia",
    )


def test_health_and_login_and_role_guard(tmp_path):
    with TestClient(create_app(make_settings(tmp_path))) as client:
        assert client.get("/healthz").status_code == 200

        unauthenticated = client.get("/api/registrations")
        assert unauthenticated.status_code == 401

        bad_login = client.post("/api/login", json={"username": "peserta", "password": "salah"})
        assert bad_login.status_code == 401

        login = client.post("/api/login", json={"username": "peserta", "password": "rahasia"})
        assert login.status_code == 200
        body = login.json()
        assert body["role"] == "participant"
        assert body["access_token"]

        token = body["access_token"]
        authorized = client.get(
            "/api/registrations", headers={"Authorization": f"Bearer {token}"}
        )
        assert authorized.status_code == 200
        assert authorized.json() == {"items": []}


def test_token_with_wrong_secret_is_rejected(tmp_path):
    import app.auth as auth

    settings = make_settings(tmp_path)
    forged = auth.create_token("secret-lain", "peserta", "participant")
    with TestClient(create_app(settings)) as client:
        response = client.get(
            "/api/registrations", headers={"Authorization": f"Bearer {forged}"}
        )
    assert response.status_code == 401


def test_operator_role_cannot_use_participant_endpoints(tmp_path):
    import app.auth as auth

    settings = make_settings(tmp_path)
    token = auth.create_token(settings.auth_secret, "operator", "operator")
    with TestClient(create_app(settings)) as client:
        response = client.get(
            "/api/registrations", headers={"Authorization": f"Bearer {token}"}
        )
    assert response.status_code == 403
