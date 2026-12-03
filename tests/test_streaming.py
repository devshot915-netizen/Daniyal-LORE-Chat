from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.app import database
from backend.app.main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    database_path = tmp_path / "stream-test.sqlite3"
    monkeypatch.setattr(database, "get_database_path", lambda: database_path)
    database.initialize_database()
    with TestClient(app) as test_client:
        yield test_client


def create_chat(client):
    plot = client.post("/api/plots", json={"title": "Streaming World"}).json()
    chat = client.post("/api/chats", params={"plot_id": plot["id"]}, json={
        "title": "Streaming Story"
    }).json()
    return chat


def test_stream_sends_tokens_before_completion(client, monkeypatch):
    from backend.app import main as main_module

    async def fake_stream(model, messages, options=None):
        yield "A "
        yield "live "
        yield "answer."

    monkeypatch.setattr(main_module, "stream_chat", fake_stream)
    chat = create_chat(client)
    response = client.post(
        f"/api/chats/{chat['id']}/messages/stream",
        json={"content": "Please continue.", "model": "local-test"}
    )
    assert response.status_code == 200
    assert '"token": "A "' in response.text
    assert '"token": "live "' in response.text
    saved = client.get(f"/api/chats/{chat['id']}/messages").json()
    assert saved[-1]["content"] == "A live answer."


def test_repetitive_stream_is_reset_and_rewritten(client, monkeypatch):
    from backend.app import main as main_module

    repeated = (
        "Mira smiles softly and looks toward the old library window while the rain falls outside. "
        "She asks whether you are waiting for someone and then quietly looks back at the doorway. "
        "The room remains still as she waits for your answer and the evening continues around you."
    )
    replacement = (
        "A bell rings in the distant tower. Mira turns toward the sound, recognizing the signal "
        "and reaching for the folded map beside her. She asks you to examine its strange markings."
    )
    calls = 0

    async def fake_stream(model, messages, options=None):
        nonlocal calls
        calls += 1
        value = repeated if calls == 1 else replacement
        for word in value.split(" "):
            yield word + " "

    monkeypatch.setattr(main_module, "stream_chat", fake_stream)
    chat = create_chat(client)
    database.execute(
        "INSERT INTO messages(id, chat_id, role, content) VALUES (?, ?, 'assistant', ?)",
        ("previous-assistant", chat["id"], repeated),
    )
    response = client.post(
        f"/api/chats/{chat['id']}/messages/stream",
        json={"content": "What happens next?", "model": "local-test"}
    )
    assert response.status_code == 200
    assert calls == 2
    assert '"reset": true' in response.text
    messages = client.get(f"/api/chats/{chat['id']}/messages").json()
    assert messages[-1]["content"].strip() == replacement
