import json

from backend.app.services.prompt_builder import build_system_prompt
from backend.app.services.sourcebook import keyword_matches, retrieve_entries


def test_sourcebook_keyword_matching_is_case_insensitive_by_default():
    assert keyword_matches("The SILVER KING returned", "silver king")
    assert not keyword_matches("silver kingdom", "silver king", whole_word=True)


def test_sourcebook_retrieval_prefers_priority_and_always_active():
    entries = [
        {"title": "Low", "keywords": json.dumps(["dragon"]), "content": "low", "priority": 10, "enabled": 1},
        {"title": "High", "keywords": json.dumps(["dragon"]), "content": "high", "priority": 90, "enabled": 1},
        {"title": "Always", "keywords": "[]", "content": "always", "priority": 1, "enabled": 1, "always_active": 1},
    ]
    result = retrieve_entries(entries, "A dragon appears")
    assert [entry["title"] for entry in result] == ["Always", "High", "Low"]


def test_prompt_builder_keeps_player_control_rule_and_separates_profiles():
    plot = {"title": "Test World", "description": "", "prompt": ""}
    character = {"name": "Mira", "description": "A scout"}
    player = {"name": "Daniyal", "description": "The player"}
    prompt = build_system_prompt(plot, [character], player, None, [])
    assert "Never invent the player's spoken dialogue" in prompt
    assert "CHARACTER: Mira" in prompt
    assert "PLAYER CHAT PROFILE" in prompt
