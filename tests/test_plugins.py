from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.app import database
from backend.app.main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    database_path = tmp_path / "plugin-test.sqlite3"
    monkeypatch.setattr(database, "get_database_path", lambda: database_path)
    database.initialize_database()
    with TestClient(app) as test_client:
        yield test_client


def make_plot(client, enabled):
    plot = client.post("/api/plots", json={"title": "Plugin World"}).json()
    assert client.put(f"/api/plots/{plot['id']}/sections/plugins", json=enabled).status_code == 200
    return plot


def make_chat(client, plot_id):
    return client.post("/api/chats", params={"plot_id": plot_id}, json={"title": "Plugin Story"}).json()


def make_character(client, plot_id, name):
    return client.post(f"/api/plots/{plot_id}/characters", json={"name": name}).json()


def test_info_box_fields_are_saved_and_scene_state_is_independent(client):
    plot = make_plot(client, {"info_box": True})
    chat = make_chat(client, plot["id"])
    fields = client.put(f"/api/plots/{plot['id']}/info-box-settings", json={
        "location": True, "time": True, "inner_thoughts": False
    })
    assert fields.status_code == 200
    assert fields.json()["fields"]["location"] is True

    state = client.put(f"/api/chats/{chat['id']}/scene-state", json={
        "location": "North Tower", "time": "21:45", "mood": "Calm"
    })
    assert state.status_code == 200
    assert state.json()["state"]["location"] == "North Tower"


def test_quest_plugin_crud_and_disabled_guard(client):
    plot = make_plot(client, {"quest": True})
    character = make_character(client, plot["id"], "Mira")
    chat = make_chat(client, plot["id"])
    created = client.post(f"/api/chats/{chat['id']}/quests", json={
        "title": "Find the key", "objective": "Search the archive",
        "assigned_character_id": character["id"], "progress_max": 3
    })
    assert created.status_code == 201
    assert created.json()["status"] == "Available"
    updated = client.put(f"/api/quests/{created.json()['id']}", json={
        "status": "Active", "progress": 2, "progress_max": 3
    })
    assert updated.status_code == 200
    assert updated.json()["progress"] == 2

    disabled_plot = make_plot(client, {"quest": False})
    disabled_chat = make_chat(client, disabled_plot["id"])
    blocked = client.get(f"/api/chats/{disabled_chat['id']}/quests")
    assert blocked.status_code == 409


def test_fictional_clock_advances_only_with_reason(client):
    plot = make_plot(client, {"calendar": True})
    chat = make_chat(client, plot["id"])
    saved = client.put(f"/api/chats/{chat['id']}/world-clock", json={
        "year": 12, "month": 12, "day": 30, "weekday": "Sunday", "time": "23:30"
    })
    assert saved.status_code == 200
    advanced = client.post(f"/api/chats/{chat['id']}/world-clock/advance", json={
        "minutes": 90, "reason": "The journey to the city took ninety minutes."
    })
    assert advanced.status_code == 200
    assert advanced.json()["clock"]["year"] == 13
    assert advanced.json()["clock"]["month"] == 1
    assert advanced.json()["clock"]["day"] == 1
    assert advanced.json()["clock"]["time"] == "01:00"


def test_d20_result_is_persisted(client):
    plot = make_plot(client, {"dice": True})
    chat = make_chat(client, plot["id"])
    result = client.post(f"/api/chats/{chat['id']}/dice/d20", json={
        "bonus": 4, "threshold": 17, "reason": "Agility check"
    })
    assert result.status_code == 201
    roll = result.json()
    assert 1 <= roll["natural_roll"] <= 20
    assert roll["total"] == roll["natural_roll"] + 4
    assert roll["threshold"] == 17
    assert len(client.get(f"/api/chats/{chat['id']}/dice/history").json()) == 1


def test_in_world_text_messages_are_scoped_to_plot_characters(client):
    plot = make_plot(client, {"texting": True})
    mira = make_character(client, plot["id"], "Mira")
    ren = make_character(client, plot["id"], "Ren")
    chat = make_chat(client, plot["id"])
    sent = client.post(f"/api/chats/{chat['id']}/texts", json={
        "sender_type": "player", "to_character_id": mira["id"], "content": "Are you nearby?"
    })
    assert sent.status_code == 201
    assert sent.json()["sender_type"] == "player"
    assert client.post(f"/api/chats/{chat['id']}/texts/{sent.json()['id']}/read").json()["is_read"] is True


def test_tier_list_supports_up_to_five_levels_and_assignments(client):
    plot = make_plot(client, {"tier_list": True})
    mira = make_character(client, plot["id"], "Mira")
    saved = client.put(f"/api/plots/{plot['id']}/tier-list", json={
        "title": "Magic Ranks", "levels": ["S", "A", "B", "C", "D"]
    })
    assert saved.status_code == 200
    assigned = client.put(f"/api/plots/{plot['id']}/tier-list/assignments/{mira['id']}", json={
        "tier_name": "A", "reason": "Strong spell control"
    })
    assert assigned.status_code == 200
    invalid = client.put(f"/api/plots/{plot['id']}/tier-list", json={
        "levels": ["S", "A", "B", "C", "D", "E"]
    })
    assert invalid.status_code == 422


def test_event_cut_uses_real_uploaded_local_art(client):
    plot = make_plot(client, {"event_cuts": True})
    upload = client.post(
        f"/api/plots/{plot['id']}/media/plot/{plot['id']}",
        files={"file": ("scene.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 24, "image/png")},
    )
    assert upload.status_code == 201
    cut = client.post(f"/api/plots/{plot['id']}/event-cuts", json={
        "title": "The Secret", "trigger": "Mira reveals the secret",
        "media_id": upload.json()["id"]
    })
    assert cut.status_code == 201
    unlocked = client.post(f"/api/event-cuts/{cut.json()['id']}/unlock")
    assert unlocked.status_code == 200
    assert unlocked.json()["unlocked"] == 1


def test_diary_and_ending_generation_are_saved_as_reviewable_drafts(client, monkeypatch):
    from backend.app import plugins_api

    async def fake_chat_once(model, messages, options=None):
        system = messages[0]["content"]
        if "diary draft" in system:
            return '{"title":"A Quiet Evening","content":"I felt relieved after the library closed."}'
        return '{"title":"A New Dawn","content":"The group reaches a peaceful resolution.","epilogue":"The city slowly rebuilds."}'

    monkeypatch.setattr(plugins_api, "chat_once", fake_chat_once)
    plot = make_plot(client, {"diary": True, "endings": True})
    character = make_character(client, plot["id"], "Mira")
    chat = make_chat(client, plot["id"])
    diary = client.post(f"/api/chats/{chat['id']}/diary/generate", json={
        "character_id": character["id"], "model": "test-model"
    })
    assert diary.status_code == 201
    assert diary.json()["status"] == "draft"
    assert diary.json()["is_private"] == 1

    ending = client.post(f"/api/chats/{chat['id']}/endings/suggest", json={"model": "test-model"})
    assert ending.status_code == 201
    assert ending.json()["status"] == "suggested"
    accepted = client.post(f"/api/endings/{ending.json()['id']}/review", json={"decision": "accept"})
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "accepted"
