from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.app import database
from backend.app.main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    database_path = tmp_path / "local-ai-providers.sqlite3"
    monkeypatch.setattr(database, "get_database_path", lambda: database_path)
    database.initialize_database()
    with TestClient(app) as test_client:
        password = "Local-Provider-Test-Admin!2026"
        setup = test_client.post("/api/admin/setup", json={"password": password})
        assert setup.status_code == 201
        login = test_client.post("/api/admin/login", json={"password": password})
        assert login.status_code == 200
        test_client.headers.update({"Authorization": "Bearer " + login.json()["token"]})
        yield test_client


def test_builtin_ollama_provider_is_created_and_api_key_is_never_returned(client):
    providers = client.get("/api/local-ai/providers").json()
    assert len(providers) == 1
    assert providers[0]["id"] == "ollama-default"
    assert providers[0]["provider_type"] == "ollama"
    assert "api_key" not in providers[0]


def test_openai_compatible_provider_is_created_with_local_url(client):
    result = client.post("/api/local-ai/providers", json={
        "name": "LM Studio",
        "provider_type": "openai_compatible",
        "base_url": "http://127.0.0.1:1234/v1",
        "api_key": "local-secret",
        "enabled": True,
    })
    assert result.status_code == 201
    provider = result.json()
    assert provider["name"] == "LM Studio"
    assert provider["base_url"] == "http://127.0.0.1:1234/v1"
    assert provider["has_api_key"] is True
    assert "local-secret" not in result.text
    listed = client.get("/api/local-ai/providers").json()
    assert len(listed) == 2


@pytest.mark.parametrize("base_url", [
    "https://api.openai.com/v1",
    "http://192.168.1.20:1234/v1",
    "http://example.com/v1",
    "file:///C:/models",
])
def test_provider_rejects_non_local_or_unsupported_urls(client, base_url):
    result = client.post("/api/local-ai/providers", json={
        "name": "Remote endpoint",
        "provider_type": "openai_compatible",
        "base_url": base_url,
    })
    assert result.status_code == 422


def test_custom_local_server_url_can_omit_v1_suffix(client):
    result = client.post("/api/local-ai/providers", json={
        "name": "llama.cpp",
        "provider_type": "openai_compatible",
        "base_url": "http://localhost:8080",
    })
    assert result.status_code == 201
    assert result.json()["base_url"] == "http://localhost:8080/v1"


def test_provider_test_and_aggregated_model_list(client, monkeypatch):
    from backend.app import local_ai_api
    from backend.app.services import local_ai_service

    added = client.post("/api/local-ai/providers", json={
        "name": "Jan",
        "provider_type": "openai_compatible",
        "base_url": "http://127.0.0.1:1337/v1",
    }).json()

    async def fake_test(provider):
        return {"success": True, "model_count": 1, "models": [
            {"name": provider["id"] + "::jan-model", "model_id": "jan-model"}
        ]}

    async def fake_discover():
        return {
            "connected": True,
            "providers": [{"id": added["id"], "connected": True, "model_count": 1}],
            "models": [{"name": added["id"] + "::jan-model", "model_id": "jan-model"}],
        }

    monkeypatch.setattr(local_ai_api, "test_provider", fake_test)
    monkeypatch.setattr(local_ai_api, "discover_all_models", fake_discover)
    tested = client.post(f"/api/local-ai/providers/{added['id']}/test")
    assert tested.status_code == 200 and tested.json()["success"] is True
    models = client.get("/api/local-ai/models").json()
    assert models["models"][0]["name"] == added["id"] + "::jan-model"


def test_non_default_provider_can_be_removed_and_model_slots_are_cleared(client):
    added = client.post("/api/local-ai/providers", json={
        "name": "Jan",
        "provider_type": "openai_compatible",
        "base_url": "http://127.0.0.1:1337/v1",
    }).json()
    database.execute(
        "INSERT INTO app_settings(key, value) VALUES ('primary_model', ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (added["id"] + "::jan-model",),
    )
    deleted = client.delete(f"/api/local-ai/providers/{added['id']}")
    assert deleted.status_code == 204
    assert database.fetch_one("SELECT value FROM app_settings WHERE key='primary_model'")["value"] == ""

    blocked = client.delete("/api/local-ai/providers/ollama-default")
    assert blocked.status_code == 409


def test_openai_compatible_stream_adapter_emits_content_tokens(client, monkeypatch):
    from backend.app.services import local_ai_service

    provider = client.post("/api/local-ai/providers", json={
        "name": "Local test server",
        "provider_type": "openai_compatible",
        "base_url": "http://127.0.0.1:1234/v1",
    }).json()
    body = (
        'data: {"choices":[{"delta":{"content":"Hello "}}]}\n\n'
        'data: {"choices":[{"delta":{"content":"local world."}}]}\n\n'
        'data: [DONE]\n\n'
    )

    async def handler(request):
        assert request.url.path == "/v1/chat/completions"
        payload = json.loads(request.content)
        assert payload["model"] == "test-model"
        assert payload["stream"] is True
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    def client_factory(**kwargs):
        return httpx.AsyncClient(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(local_ai_service, "httpx", SimpleNamespace(AsyncClient=client_factory))
    tokens = []

    async def collect():
        async for token in local_ai_service.stream_chat(
            provider["id"] + "::test-model",
            [{"role": "user", "content": "Hello"}],
            {"num_ctx": 4096},
        ):
            tokens.append(token)

    import asyncio
    asyncio.run(collect())
    assert "".join(tokens) == "Hello local world."


def test_invalid_or_missing_provider_model_reference_is_rejected(client):
    from backend.app.services.local_ai_service import parse_model_reference

    with pytest.raises(ValueError):
        parse_model_reference("missing-provider::model")
