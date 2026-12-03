from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.app import database
from backend.app.main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    database_path = tmp_path / "admin-security.sqlite3"
    monkeypatch.setattr(database, "get_database_path", lambda: database_path)
    database.initialize_database()
    with TestClient(app) as test_client:
        yield test_client


def create_admin(client):
    setup = client.post("/api/admin/setup", json={"password": "My-Lore-Admin!2026-Strong"})
    assert setup.status_code == 201
    login = client.post("/api/admin/login", json={"password": "My-Lore-Admin!2026-Strong"})
    assert login.status_code == 200
    return login.json()["token"]


def test_first_run_admin_setup_hashes_password_and_allows_login(client):
    assert client.get("/api/admin/status").json() == {"configured": False, "authenticated": False}
    setup = client.post("/api/admin/setup", json={"password": "My-Lore-Admin!2026-Strong"})
    assert setup.status_code == 201
    credential = database.fetch_one("SELECT salt, password_hash FROM admin_credentials WHERE id=1")
    assert credential["salt"]
    assert credential["password_hash"] != "My-Lore-Admin!2026-Strong"
    assert "My-Lore-Admin!2026-Strong" not in str(credential)
    login = client.post("/api/admin/login", json={"password": "My-Lore-Admin!2026-Strong"})
    assert login.status_code == 200
    token = login.json()["token"]
    assert len(token) >= 48
    assert client.get("/api/admin/status", headers={"Authorization": "Bearer " + token}).json()["authenticated"] is True


def test_admin_password_setup_is_one_time_and_requires_minimum_length(client):
    assert client.post("/api/admin/setup", json={"password": "short"}).status_code == 422
    create_admin(client)
    assert client.post("/api/admin/setup", json={"password": "Another-Strong-Admin!2026"}).status_code == 409


def test_wrong_password_is_rejected(client):
    create_admin(client)
    assert client.post("/api/admin/login", json={"password": "incorrect-password"}).status_code == 401


def test_sensitive_local_ai_and_model_management_routes_require_admin(client):
    provider = client.post("/api/local-ai/providers", json={
        "name": "Blocked", "provider_type": "openai_compatible",
        "base_url": "http://127.0.0.1:1234/v1"
    })
    assert provider.status_code == 401
    config = client.put("/api/models/config", json={
        "primary_model": "local::test", "utility_model": "", "default_context_length": 4096
    })
    assert config.status_code == 401
    imported = client.post("/api/ollama/import", json={
        "gguf_path": "C:/Models/test.gguf", "model_tag": "test-model"
    })
    assert imported.status_code == 401
    upload = client.post(
        "/api/admin/models/import-upload",
        data={"model_tag": "test-model"},
        files={"file": ("test.gguf", b"not-a-real-model", "application/octet-stream")}
    )
    assert upload.status_code == 401
    assert client.get("/api/local-ai/providers").status_code == 200


def test_authenticated_admin_can_manage_engines_and_change_model_slots(client):
    token = create_admin(client)
    headers = {"Authorization": "Bearer " + token}
    provider = client.post("/api/local-ai/providers", headers=headers, json={
        "name": "LM Studio", "provider_type": "openai_compatible",
        "base_url": "http://127.0.0.1:1234/v1"
    })
    assert provider.status_code == 201
    config = client.put("/api/models/config", headers=headers, json={
        "primary_model": provider.json()["id"] + "::local-model",
        "utility_model": "", "default_context_length": 4096
    })
    assert config.status_code == 200
    changed = client.post("/api/admin/change-password", headers=headers, json={
        "current_password": "My-Lore-Admin!2026-Strong",
        "new_password": "My-New-Lore-Admin!2026-Strong"
    })
    assert changed.status_code == 200
    assert client.get("/api/admin/status", headers=headers).json()["authenticated"] is False
    assert client.post("/api/admin/login", json={"password": "My-New-Lore-Admin!2026-Strong"}).status_code == 200


def test_logout_invalidates_administrator_session(client):
    token = create_admin(client)
    headers = {"Authorization": "Bearer " + token}
    assert client.post("/api/admin/logout", headers=headers).status_code == 200
    assert client.get("/api/admin/status", headers=headers).json()["authenticated"] is False
    rejected = client.put("/api/models/config", headers=headers, json={
        "primary_model": "", "utility_model": "", "default_context_length": 4096
    })
    assert rejected.status_code == 401
