from __future__ import annotations

import ipaddress
import json
import os
import uuid
from collections.abc import AsyncIterator
from urllib.parse import urlsplit, urlunsplit

import httpx

from .. import database


DEFAULT_OLLAMA_ID = "ollama-default"
SUPPORTED_PROVIDER_TYPES = {"ollama", "openai_compatible"}


def initialize_local_ai_schema() -> None:
    with database.connect() as connection:
        connection.executescript("""
        CREATE TABLE IF NOT EXISTS local_ai_providers (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            provider_type TEXT NOT NULL CHECK(provider_type IN ('ollama', 'openai_compatible')),
            base_url TEXT NOT NULL,
            api_key TEXT NOT NULL DEFAULT '',
            enabled INTEGER NOT NULL DEFAULT 1,
            is_default INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_local_ai_providers_enabled
            ON local_ai_providers(enabled, is_default);
        """)
        existing = connection.execute(
            "SELECT id FROM local_ai_providers WHERE id=?",
            (DEFAULT_OLLAMA_ID,),
        ).fetchone()
        if not existing:
            try:
                default_url = normalize_base_url(
                    "ollama",
                    os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434"),
                )
            except ValueError:
                default_url = "http://127.0.0.1:11434"
            connection.execute(
                """INSERT INTO local_ai_providers
                (id, name, provider_type, base_url, enabled, is_default)
                VALUES (?, 'Ollama', 'ollama', ?, 1, 1)""",
                (DEFAULT_OLLAMA_ID, default_url),
            )
        connection.commit()


def normalize_base_url(provider_type: str, value: str) -> str:
    if provider_type not in SUPPORTED_PROVIDER_TYPES:
        raise ValueError("Provider type must be Ollama or OpenAI-compatible")
    raw = str(value or "").strip()
    if not raw:
        raise ValueError("Enter a local server address")
    parsed = urlsplit(raw)
    if parsed.scheme != "http" or not parsed.hostname:
        raise ValueError("Local AI servers must use an http:// address")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Credentials, query strings and fragments are not allowed in the server address")
    hostname = parsed.hostname.casefold()
    try:
        address = ipaddress.ip_address(hostname)
        is_loopback = address.is_loopback
    except ValueError:
        is_loopback = hostname == "localhost"
    if not is_loopback:
        raise ValueError("For privacy, LORE only connects to this computer (127.0.0.1, ::1 or localhost)")
    path = parsed.path.rstrip("/")
    if provider_type == "ollama":
        if path not in {"", "/"} and path != "/api":
            raise ValueError("Ollama address should be the server root, for example http://127.0.0.1:11434")
        path = ""
    else:
        if path.endswith("/v1"):
            pass
        elif not path:
            path = "/v1"
        else:
            raise ValueError("OpenAI-compatible address should end with /v1")
    return urlunsplit((parsed.scheme, parsed.netloc, path, "", "")).rstrip("/")


def create_provider_record(payload: dict, provider_id: str | None = None) -> dict:
    provider_type = str(payload.get("provider_type", "")).strip()
    base_url = normalize_base_url(provider_type, payload.get("base_url", ""))
    name = str(payload.get("name", "")).strip()[:60]
    if not name:
        raise ValueError("Provider name is required")
    api_key = str(payload.get("api_key", "")).strip()
    if len(api_key) > 500:
        raise ValueError("Local API token is too long")
    return {
        "id": provider_id or str(uuid.uuid4()),
        "name": name,
        "provider_type": provider_type,
        "base_url": base_url,
        "api_key": api_key,
        "enabled": int(bool(payload.get("enabled", True))),
    }


def safe_provider(provider: dict) -> dict:
    return {
        "id": provider["id"],
        "name": provider["name"],
        "provider_type": provider["provider_type"],
        "base_url": provider["base_url"],
        "enabled": bool(provider["enabled"]),
        "is_default": bool(provider["is_default"]),
        "has_api_key": bool(provider.get("api_key")),
    }


def get_provider(provider_id: str) -> dict:
    provider = database.fetch_one("SELECT * FROM local_ai_providers WHERE id=?", (provider_id,))
    if not provider:
        raise ValueError("Local AI provider was not found")
    return provider


def list_providers(include_disabled: bool = True) -> list[dict]:
    clause = "" if include_disabled else "WHERE enabled=1"
    return database.fetch_all(
        f"SELECT * FROM local_ai_providers {clause} ORDER BY is_default DESC, name COLLATE NOCASE"
    )


def parse_model_reference(model_reference: str) -> tuple[dict, str]:
    value = str(model_reference or "").strip()
    if "::" in value:
        provider_id, model_id = value.split("::", 1)
        if not provider_id or not model_id:
            raise ValueError("Select a valid local model")
        provider = get_provider(provider_id)
    else:
        provider = database.fetch_one(
            "SELECT * FROM local_ai_providers WHERE is_default=1 AND enabled=1 ORDER BY name LIMIT 1"
        )
        if not provider:
            provider = database.fetch_one(
                "SELECT * FROM local_ai_providers WHERE enabled=1 ORDER BY name LIMIT 1"
            )
        if not provider:
            raise ValueError("Enable a local AI provider in Settings first")
        model_id = value
    if not provider["enabled"]:
        raise ValueError("The selected local AI provider is disabled")
    return provider, model_id


def model_reference(provider_id: str, model_id: str) -> str:
    return provider_id + "::" + model_id


def _headers(provider: dict) -> dict:
    headers = {"Accept": "application/json"}
    if provider.get("api_key"):
        headers["Authorization"] = "Bearer " + provider["api_key"]
    return headers


async def discover_provider_models(provider: dict) -> list[dict]:
    base_url = provider["base_url"].rstrip("/")
    headers = _headers(provider)
    async with httpx.AsyncClient(timeout=8, follow_redirects=False) as client:
        if provider["provider_type"] == "ollama":
            response = await client.get(base_url + "/api/tags", headers=headers)
            response.raise_for_status()
            raw_models = response.json().get("models", [])
            models = []
            for item in raw_models:
                model_id = str(item.get("name", "")).strip()
                if not model_id:
                    continue
                details = item.get("details") or {}
                models.append({
                    "name": model_reference(provider["id"], model_id),
                    "model_id": model_id,
                    "provider_id": provider["id"],
                    "provider_name": provider["name"],
                    "provider_type": provider["provider_type"],
                    "label": provider["name"] + " · " + model_id,
                    "size": item.get("size", 0),
                    "family": details.get("family", ""),
                })
            return models

        response = await client.get(base_url + "/models", headers=headers)
        response.raise_for_status()
        payload = response.json()
        raw_models = payload.get("data", payload.get("models", []))
        models = []
        for item in raw_models:
            model_id = str(item.get("id", item.get("name", ""))).strip()
            if not model_id:
                continue
            models.append({
                "name": model_reference(provider["id"], model_id),
                "model_id": model_id,
                "provider_id": provider["id"],
                "provider_name": provider["name"],
                "provider_type": provider["provider_type"],
                "label": provider["name"] + " · " + model_id,
                "size": 0,
                "family": "OpenAI-compatible",
            })
        return models


async def discover_all_models() -> dict:
    providers = list_providers(include_disabled=False)
    models: list[dict] = []
    statuses = []
    for provider in providers:
        try:
            available = await discover_provider_models(provider)
            models.extend(available)
            statuses.append({
                **safe_provider(provider),
                "connected": True,
                "model_count": len(available),
                "error": "",
            })
        except (httpx.HTTPError, ValueError, KeyError) as error:
            statuses.append({
                **safe_provider(provider),
                "connected": False,
                "model_count": 0,
                "error": str(error),
            })
    return {
        "connected": any(item["connected"] for item in statuses),
        "providers": statuses,
        "models": models,
    }


async def test_provider(provider: dict) -> dict:
    models = await discover_provider_models(provider)
    return {"success": True, "model_count": len(models), "models": models}


def _openai_options(options: dict | None) -> dict:
    source = options or {}
    result = {}
    for key in ("temperature", "top_p", "frequency_penalty", "presence_penalty", "seed"):
        if key in source:
            result[key] = source[key]
    if "num_predict" in source and int(source["num_predict"]) > 0:
        result["max_tokens"] = int(source["num_predict"])
    return result


async def stream_chat(model: str, messages: list[dict], options: dict | None = None) -> AsyncIterator[str]:
    provider, model_id = parse_model_reference(model)
    base_url = provider["base_url"].rstrip("/")
    headers = _headers(provider)
    headers["Content-Type"] = "application/json"

    if provider["provider_type"] == "ollama":
        payload = {
            "model": model_id,
            "messages": messages,
            "stream": True,
            "options": options or {"num_ctx": 4096},
        }
        async with httpx.AsyncClient(timeout=None, follow_redirects=False) as client:
            async with client.stream("POST", base_url + "/api/chat", json=payload, headers=headers) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if not line:
                        continue
                    packet = json.loads(line)
                    token = packet.get("message", {}).get("content", "")
                    if token:
                        yield token
                    if packet.get("done"):
                        break
        return

    payload = {
        "model": model_id,
        "messages": messages,
        "stream": True,
        **_openai_options(options),
    }
    async with httpx.AsyncClient(timeout=None, follow_redirects=False) as client:
        async with client.stream(
            "POST",
            base_url + "/chat/completions",
            json=payload,
            headers=headers,
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                packet = json.loads(data)
                choices = packet.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                token = delta.get("content", "")
                if isinstance(token, str) and token:
                    yield token
                elif isinstance(token, list):
                    for part in token:
                        if isinstance(part, dict) and isinstance(part.get("text"), str):
                            yield part["text"]


async def chat_once(model: str, messages: list[dict], options: dict | None = None) -> str:
    provider, model_id = parse_model_reference(model)
    base_url = provider["base_url"].rstrip("/")
    headers = _headers(provider)
    headers["Content-Type"] = "application/json"

    if provider["provider_type"] == "ollama":
        payload = {
            "model": model_id,
            "messages": messages,
            "stream": False,
            "options": options or {"num_ctx": 4096},
        }
        async with httpx.AsyncClient(timeout=240, follow_redirects=False) as client:
            response = await client.post(base_url + "/api/chat", json=payload, headers=headers)
            response.raise_for_status()
            result = response.json()
            return str(result.get("message", {}).get("content", ""))

    payload = {
        "model": model_id,
        "messages": messages,
        "stream": False,
        **_openai_options(options),
    }
    async with httpx.AsyncClient(timeout=240, follow_redirects=False) as client:
        response = await client.post(
            base_url + "/chat/completions",
            json=payload,
            headers=headers,
        )
        response.raise_for_status()
        result = response.json()
        choices = result.get("choices") or []
        if not choices:
            return ""
        message = choices[0].get("message") or {}
        return str(message.get("content", ""))
