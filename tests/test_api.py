from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.app import database
from backend.app.creator_api import initialize_creator_schema
from backend.app.main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    database_path = tmp_path / "test-lore.sqlite3"
    monkeypatch.setattr(database, "get_database_path", lambda: database_path)
    database.initialize_database()
    initialize_creator_schema()
    with TestClient(app) as test_client:
        yield test_client


def create_plot(client, title="Test Plot"):
    response = client.post("/api/plots", json={
        "title": title,
        "description": "A test world",
        "prompt": "Respect user agency."
    })
    assert response.status_code == 201
    return response.json()


def test_plot_crud_persists(client):
    plot = create_plot(client)
    plot_id = plot["id"]
    response = client.get("/api/plots/" + plot_id)
    assert response.status_code == 200
    assert response.json()["title"] == "Test Plot"
    updated = client.put("/api/plots/" + plot_id, json={
        "title": "Updated Plot", "description": "Updated", "prompt": "Keep continuity."
    })
    assert updated.status_code == 200
    assert updated.json()["title"] == "Updated Plot"


def test_character_and_player_profile_limits_are_separate(client):
    plot = create_plot(client)
    plot_id = plot["id"]

    for index in range(10):
        result = client.post(f"/api/plots/{plot_id}/characters", json={"name": f"NPC {index}"})
        assert result.status_code == 201
    too_many_characters = client.post(f"/api/plots/{plot_id}/characters", json={"name": "NPC overflow"})
    assert too_many_characters.status_code == 409

    for index in range(5):
        result = client.post(f"/api/plots/{plot_id}/chat-profiles", json={"name": f"Player {index}"})
        assert result.status_code == 201
    too_many_profiles = client.post(f"/api/plots/{plot_id}/chat-profiles", json={"name": "Player overflow"})
    assert too_many_profiles.status_code == 409


def test_episode_limit_and_default_episode(client):
    plot = create_plot(client)
    plot_id = plot["id"]
    created = client.post(f"/api/plots/{plot_id}/episodes", json={
        "title": "Opening", "opening_scene": "A quiet morning.", "is_default": True
    })
    assert created.status_code == 201
    assert created.json()["is_default"] == 1

    for index in range(4):
        assert client.post(f"/api/plots/{plot_id}/episodes", json={"title": f"Episode {index}"}).status_code == 201
    overflow = client.post(f"/api/plots/{plot_id}/episodes", json={"title": "Episode overflow"})
    assert overflow.status_code == 409


def test_sections_character_details_and_mannerisms(client):
    plot = create_plot(client)
    plot_id = plot["id"]
    style = {"response_length": "short", "point_of_view": "third", "atmosphere": ["Fantasy"]}
    saved_style = client.put(f"/api/plots/{plot_id}/sections/style", json=style)
    assert saved_style.status_code == 200
    assert saved_style.json()["data"] == style

    character = client.post(f"/api/plots/{plot_id}/characters", json={"name": "Mira"}).json()
    details = {"speech_pattern": "Quiet and deliberate", "goals": "Protect the library"}
    saved_details = client.put(f"/api/characters/{character['id']}/details", json=details)
    assert saved_details.status_code == 200
    assert saved_details.json()["details"] == details

    mannerism = client.post(f"/api/characters/{character['id']}/mannerisms", json={
        "category": "Greeting", "content": "@Mira:\\n*She nods.*\\nGood morning."
    })
    assert mannerism.status_code == 201
    assert len(client.get(f"/api/characters/{character['id']}/mannerisms").json()) == 1


def test_sourcebook_keyword_limit_and_chat_scope_validation(client):
    plot = create_plot(client)
    plot_id = plot["id"]
    book = client.post(f"/api/plots/{plot_id}/sourcebooks", json={"title": "World Lore"})
    assert book.status_code == 201

    entry = client.post(f"/api/sourcebooks/{book.json()['id']}/entries", json={
        "title": "Silver Kingdom", "keywords": ["Silver Kingdom", "capital"],
        "content": "The capital is built beside a silver river.", "priority": 90
    })
    assert entry.status_code == 201

    invalid = client.post(f"/api/sourcebooks/{book.json()['id']}/entries", json={
        "title": "Too many keys", "keywords": ["a", "b", "c", "d", "e", "f"], "content": "Invalid"
    })
    assert invalid.status_code == 422

    other_plot = create_plot(client, "Different World")
    profile = client.post(f"/api/plots/{other_plot['id']}/chat-profiles", json={"name": "Other Player"}).json()
    invalid_chat = client.post("/api/chats", params={"plot_id": plot_id}, json={
        "title": "Cross-world", "chat_profile_id": profile["id"]
    })
    assert invalid_chat.status_code == 400
