from __future__ import annotations

import json
import uuid

import pytest
from fastapi.testclient import TestClient

from backend.app import database
from backend.app.main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    database_path = tmp_path / "suggestion-test.sqlite3"
    monkeypatch.setattr(database, "get_database_path", lambda: database_path)
    database.initialize_database()
    with TestClient(app) as test_client:
        yield test_client


def create_chat(client):
    plot = client.post("/api/plots", json={"title": "Suggestion World"}).json()
    chat = client.post("/api/chats", params={"plot_id": plot["id"]}, json={
        "title": "Suggestion Story"
    }).json()
    database.execute(
        "INSERT INTO messages(id, chat_id, role, content) VALUES (?, ?, 'assistant', ?)",
        (str(uuid.uuid4()), chat["id"], "Mira: The library is quiet tonight."),
    )
    database.execute(
        "INSERT INTO messages(id, chat_id, role, content) VALUES (?, ?, 'user', ?)",
        (str(uuid.uuid4()), chat["id"], "I look around the library and ask whether she is waiting for someone."),
    )
    return chat


def test_smart_replies_are_saved_but_never_auto_sent(client, monkeypatch):
    from backend.app import suggestion_api

    async def fake_chat_once(model, messages, options=None):
        return json.dumps([
            {"label": "Ask gently", "text": "Are you waiting for someone?"},
            {"label": "Offer help", "text": "Would you like me to help find the book?"},
            {"label": "Stay quiet", "text": "I take a seat nearby and wait."}
        ])

    monkeypatch.setattr(suggestion_api, "chat_once", fake_chat_once)
    chat = create_chat(client)
    result = client.post(
        f"/api/chats/{chat['id']}/suggestions/smart-replies",
        json={"model": "utility-test"}
    )
    assert result.status_code == 200
    assert result.json()["count"] == 3
    assert len(client.get(f"/api/chats/{chat['id']}/messages").json()) == 2
    assert len(client.get(f"/api/chats/{chat['id']}/suggestions").json()) == 3


def test_story_choices_support_keyword_and_sentence_modes(client, monkeypatch):
    from backend.app import suggestion_api

    async def fake_chat_once(model, messages, options=None):
        return '[{"label":"Ask about the letter","preview":"Find out who sent the sealed letter."},{"label":"Inspect the desk","preview":"Look for clues without touching private papers."}]'

    monkeypatch.setattr(suggestion_api, "chat_once", fake_chat_once)
    chat = create_chat(client)
    result = client.post(
        f"/api/chats/{chat['id']}/suggestions/story-choices",
        json={"model": "utility-test", "mode": "keyword"}
    )
    assert result.status_code == 200
    assert result.json()["mode"] == "keyword"
    assert result.json()["count"] == 2

    invalid = client.post(
        f"/api/chats/{chat['id']}/suggestions/story-choices",
        json={"model": "utility-test", "mode": "automatic"}
    )
    assert invalid.status_code == 422


def test_suggestion_parser_accepts_json_fence_and_rejects_bad_payload():
    from backend.app.suggestion_api import parse_suggestions

    fence = chr(96) * 3
    result = parse_suggestions(fence + "json\n[{\"label\":\"Ask\",\"text\":\"Hello.\"}]\n" + fence)
    assert result[0]["label"] == "Ask"
    with pytest.raises(ValueError):
        parse_suggestions("not JSON")
