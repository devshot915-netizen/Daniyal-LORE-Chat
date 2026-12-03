from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.app import database
from backend.app.creator_api import initialize_creator_schema
from backend.app.memory_api import initialize_memory_schema
from backend.app.main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    database_path = tmp_path / "memory-test.sqlite3"
    monkeypatch.setattr(database, "get_database_path", lambda: database_path)
    database.initialize_database()
    initialize_creator_schema()
    initialize_memory_schema()
    with TestClient(app) as test_client:
        yield test_client


def create_world(client, title="Memory World"):
    plot = client.post("/api/plots", json={"title": title}).json()
    return plot


def create_chat(client, plot_id, profile_id=None):
    response = client.post("/api/chats", params={"plot_id": plot_id}, json={
        "title": "Memory Test",
        "chat_profile_id": profile_id
    })
    assert response.status_code == 201
    return response.json()


def test_memory_isolation_between_chats_and_plots(client):
    world_a = create_world(client, "World A")
    world_b = create_world(client, "World B")
    profile_a = client.post(
        f"/api/plots/{world_a['id']}/chat-profiles", json={"name": "Player A"}
    ).json()
    profile_b = client.post(
        f"/api/plots/{world_a['id']}/chat-profiles", json={"name": "Player B"}
    ).json()
    chat_a = create_chat(client, world_a["id"], profile_a["id"])
    chat_b = create_chat(client, world_a["id"], profile_b["id"])
    chat_c = create_chat(client, world_b["id"])

    saved = client.post(f"/api/chats/{chat_a['id']}/memories", json={
        "memory_type": "relationship_fact",
        "content": "Mira promised Daniyal she would protect the old library.",
        "priority": 95,
        "confidence": 1,
        "pinned": True,
        "verified": True
    })
    assert saved.status_code == 201
    assert len(client.get(f"/api/chats/{chat_a['id']}/memories").json()) == 1
    assert client.get(f"/api/chats/{chat_b['id']}/memories").json() == []
    assert client.get(f"/api/chats/{chat_c['id']}/memories").json() == []


def test_summary_scene_state_and_timeline_persist(client):
    world = create_world(client)
    chat = create_chat(client, world["id"])
    chat_id = chat["id"]

    summary = client.put(f"/api/chats/{chat_id}/summary", json={
        "content": "Mira and the player arrived at the academy library."
    })
    assert summary.status_code == 200
    assert "academy library" in client.get(f"/api/chats/{chat_id}/summary").json()["content"]

    scene = client.put(f"/api/chats/{chat_id}/scene-state", json={
        "location": "Academy Library", "time": "17:30", "weather": "Rain"
    })
    assert scene.status_code == 200
    assert scene.json()["state"]["location"] == "Academy Library"

    event = client.post(f"/api/chats/{chat_id}/timeline", json={
        "title": "The library promise", "description": "Mira made a promise.", "verified": True
    })
    assert event.status_code == 201
    assert client.get(f"/api/chats/{chat_id}/timeline").json()[0]["title"] == "The library promise"


def test_relationships_are_plot_scoped_and_validated(client):
    world = create_world(client)
    plot_id = world["id"]
    mira = client.post(f"/api/plots/{plot_id}/characters", json={"name": "Mira"}).json()
    ren = client.post(f"/api/plots/{plot_id}/characters", json={"name": "Ren"}).json()
    chat = create_chat(client, plot_id)

    relationship = client.post(f"/api/chats/{chat['id']}/relationships", json={
        "character_a_id": mira["id"],
        "character_b_id": ren["id"],
        "relationship_type": "Friends",
        "trust": 78,
        "affection": 42,
        "rivalry": 5,
        "respect": 90,
        "status": "Growing trust"
    })
    assert relationship.status_code == 201
    assert relationship.json()["trust"] == 78
    assert len(client.get(f"/api/chats/{chat['id']}/relationships").json()) == 1


def test_memory_retrieval_prioritizes_pinned_and_relevant_facts():
    from backend.app.services.memory_service import retrieve_relevant_memories

    memories = [
        {"id": "a", "content": "Mira protects the old library", "priority": 50, "confidence": 0.9},
        {"id": "b", "content": "The capital is north of the sea", "priority": 90, "confidence": 1},
        {"id": "c", "content": "Mira promised to protect the old library", "priority": 20,
         "confidence": 0.6, "pinned": 1}
    ]
    result = retrieve_relevant_memories(memories, "Mira and the library", limit=2)
    assert [item["id"] for item in result] == ["c", "a"]
