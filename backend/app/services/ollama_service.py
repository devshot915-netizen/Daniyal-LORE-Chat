from __future__ import annotations

import json
import os
from collections.abc import AsyncIterator

import httpx


def ollama_base_url() -> str:
    return os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")


async def list_models() -> list[dict]:
    async with httpx.AsyncClient(timeout=5) as client:
        response = await client.get(ollama_base_url() + "/api/tags")
        response.raise_for_status()
        return response.json().get("models", [])


async def stream_chat(model: str, messages: list[dict], options: dict | None = None) -> AsyncIterator[str]:
    payload = {"model": model, "messages": messages, "stream": True, "options": options or {"num_ctx": 4096}}
    async with httpx.AsyncClient(timeout=None) as client:
        async with client.stream("POST", ollama_base_url() + "/api/chat", json=payload) as response:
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



async def chat_once(model: str, messages: list[dict], options: dict | None = None) -> str:
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "options": options or {"num_ctx": 4096},
    }
    async with httpx.AsyncClient(timeout=240) as client:
        response = await client.post(ollama_base_url() + "/api/chat", json=payload)
        response.raise_for_status()
        result = response.json()
        return str(result.get("message", {}).get("content", ""))
