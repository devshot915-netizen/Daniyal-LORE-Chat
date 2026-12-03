from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from backend.app import database
from backend.app.main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    database_path = tmp_path / "chat-management-test.sqlite3"
    monkeypatch.setattr(database, "get_database_path", lambda: database_path)
    database.initialize_database()
    with TestClient(app) as test_client:
        yield test_client


def create_chat(client):
    plot = client.post("/api/plots", json={"title": "Chat Management World"}).json()
    chat = client.post("/api/chats", params={"plot_id": plot["id"]}, json={
        "title": "First Conversation"
    }).json()
    return chat


def add_message(chat_id, role, content, parent=None):
    message_id = str(uuid.uuid4())
    database.execute(
        "INSERT INTO messages(id, chat_id, role, content, parent_message_id) VALUES (?, ?, ?, ?, ?)",
        (message_id, chat_id, role, content, parent),
    )
    return message_id


def test_archived_chat_can_be_restored(client):
    chat = create_chat(client)
    archived = client.patch(f"/api/chats/{chat['id']}", json={"archived": True})
    assert archived.status_code == 200
    assert archived.json()["archived"] == 1
    assert client.get("/api/chats").json() == []
    archived_list = client.get("/api/chats?include_archived=true").json()
    assert len(archived_list) == 1
    assert archived_list[0]["id"] == chat["id"]

    restored = client.patch(f"/api/chats/{chat['id']}", json={"archived": False})
    assert restored.status_code == 200
    assert restored.json()["archived"] == 0
    assert len(client.get("/api/chats").json()) == 1


def test_message_bookmark_edit_and_truncation(client):
    chat = create_chat(client)
    user_id = add_message(chat["id"], "user", "I enter the library.")
    assistant_id = add_message(chat["id"], "assistant", "Mira looks up.")
    tail_id = add_message(chat["id"], "user", "I ask about the letter.")

    saved = client.post(f"/api/chats/{chat['id']}/messages/{assistant_id}/bookmark")
    assert saved.status_code == 200
    assert saved.json()["bookmarked"] is True
    assert client.get(f"/api/chats/{chat['id']}/bookmarks").json()[0]["id"] == assistant_id

    edited = client.put(f"/api/messages/{user_id}", json={
        "content": "I quietly enter the old library.", "truncate_after": True
    })
    assert edited.status_code == 200
    remaining = client.get(f"/api/chats/{chat['id']}/messages").json()
    assert len(remaining) == 1
    assert remaining[0]["content"] == "I quietly enter the old library."
    assert all(message["id"] != tail_id for message in remaining)


def test_branch_copies_only_up_to_selected_message(client):
    chat = create_chat(client)
    first = add_message(chat["id"], "user", "I arrive.")
    second = add_message(chat["id"], "assistant", "Mira greets me.", first)
    add_message(chat["id"], "user", "I ask about the garden.", second)

    branched = client.post(f"/api/chats/{chat['id']}/branch", json={
        "message_id": second, "title": "Garden Alternative"
    })
    assert branched.status_code == 201
    copied = client.get(f"/api/chats/{branched.json()['id']}/messages").json()
    assert len(copied) == 2
    assert copied[0]["content"] == "I arrive."
    assert copied[1]["content"] == "Mira greets me."


def test_chat_export_supports_all_declared_formats(client):
    chat = create_chat(client)
    add_message(chat["id"], "user", "Hello.")
    add_message(chat["id"], "assistant", "Welcome.")

    for format_name, expected_type in (
        ("txt", "text/plain"),
        ("markdown", "text/markdown"),
        ("json", "application/json"),
    ):
        response = client.get(f"/api/chats/{chat['id']}/export?format={format_name}")
        assert response.status_code == 200
        assert expected_type in response.headers["content-type"]
        assert "Hello." in response.text
    invalid = client.get(f"/api/chats/{chat['id']}/export?format=pdf")
    assert invalid.status_code == 422
