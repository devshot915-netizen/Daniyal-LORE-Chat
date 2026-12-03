from __future__ import annotations

import json
import re
import uuid

from fastapi import APIRouter, Body, HTTPException

from . import database
from .services.local_ai_service import chat_once

router = APIRouter(prefix="/api", tags=["story-suggestions"])


def initialize_suggestion_schema() -> None:
    with database.connect() as connection:
        connection.executescript("""
        CREATE TABLE IF NOT EXISTS story_suggestions (
            id TEXT PRIMARY KEY,
            chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
            suggestion_type TEXT NOT NULL,
            label TEXT NOT NULL DEFAULT '',
            preview TEXT NOT NULL DEFAULT '',
            content TEXT NOT NULL,
            mode TEXT NOT NULL DEFAULT 'sentence',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_story_suggestions_chat
            ON story_suggestions(chat_id, suggestion_type, created_at);
        """)
        connection.commit()


def parse_suggestions(raw: str):
    value = (raw or "").strip()
    fence = chr(96) * 3
    if value.startswith(fence):
        value = re.sub(r"^" + re.escape(fence) + r"(?:json)?\s*", "", value, flags=re.IGNORECASE)
        value = re.sub(r"\s*" + re.escape(fence) + r"$", "", value)
    parsed, _ = json.JSONDecoder().raw_decode(value)
    if isinstance(parsed, dict):
        parsed = parsed.get("suggestions", parsed.get("choices", []))
    if not isinstance(parsed, list):
        raise ValueError("Suggestion response must be a JSON list")
    return parsed


def load_chat(chat_id: str) -> dict:
    item = database.fetch_one("SELECT * FROM chats WHERE id=?", (chat_id,))
    if not item:
        raise HTTPException(status_code=404, detail="Chat not found")
    return item


def recent_transcript(chat_id: str) -> str:
    rows = database.fetch_all(
        "SELECT role, content FROM messages WHERE chat_id=? ORDER BY rowid DESC LIMIT 14",
        (chat_id,),
    )
    rows.reverse()
    return "\n".join(f"{row['role'].upper()}: {row['content']}" for row in rows)


async def create_suggestions(chat_id: str, payload: dict, suggestion_type: str):
    chat = load_chat(chat_id)
    model = str(payload.get("model") or "").strip()
    if not model:
        config = database.fetch_one("SELECT value FROM app_settings WHERE key='utility_model'")
        primary = database.fetch_one("SELECT value FROM app_settings WHERE key='primary_model'")
        model = (config["value"] if config and config["value"] else primary["value"] if primary else "")
    if not model:
        raise HTTPException(status_code=400, detail="Choose a local utility model in Settings")
    transcript = recent_transcript(chat_id)
    if not transcript:
        raise HTTPException(status_code=400, detail="There is no story context to use yet")

    if suggestion_type == "smart_reply":
        instruction = (
            "Generate 2 to 4 distinct, natural next messages the PLAYER could choose to send. "
            "They must fit the exact recent scene and player chat profile. Do not speak as an NPC. "
            "Return JSON only as an array of objects with keys label and text. "
            "These are editable suggestions. Never send or execute them automatically."
        )
        mode = "sentence"
    else:
        mode = str(payload.get("mode", "sentence"))
        if mode not in {"keyword", "sentence"}:
            raise HTTPException(status_code=422, detail="Story Choice mode must be keyword or sentence")
        if mode == "keyword":
            instruction = (
                "Generate 2 to 4 different story choices. Return JSON only as an array of objects "
                "with keys label and preview. Labels are short action names; previews explain likely intent "
                "without deciding the player's action."
            )
        else:
            instruction = (
                "Generate 2 to 4 exact player action or dialogue options. Return JSON only as an array "
                "of objects with keys label and text. Never execute a choice or decide it for the player."
            )

    try:
        raw = await chat_once(
            model,
            [
                {"role": "system", "content": instruction + " Respect all continuity and player agency. Do not invent a forced crisis."},
                {"role": "user", "content": transcript},
            ],
            {"num_ctx": 4096, "temperature": 0.65},
        )
        values = parse_suggestions(raw)
    except (ValueError, json.JSONDecodeError) as error:
        raise HTTPException(status_code=502, detail="The utility model returned invalid suggestion data") from error

    stored = []
    for value in values[:4]:
        if isinstance(value, str):
            item = {"label": "", "text": value, "preview": ""}
        elif isinstance(value, dict):
            item = {
                "label": str(value.get("label", ""))[:100],
                "text": str(value.get("text", ""))[:1200],
                "preview": str(value.get("preview", ""))[:500],
            }
        else:
            continue
        content = item["text"] or item["preview"]
        if not content:
            continue
        identifier = str(uuid.uuid4())
        database.execute(
            """INSERT INTO story_suggestions
            (id, chat_id, suggestion_type, label, preview, content, mode)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (identifier, chat_id, suggestion_type, item["label"], item["preview"], content, mode),
        )
        stored.append(database.fetch_one("SELECT * FROM story_suggestions WHERE id=?", (identifier,)))
    if not stored:
        raise HTTPException(status_code=502, detail="The utility model returned no usable suggestions")
    return {"suggestions": stored, "count": len(stored), "mode": mode}


@router.post("/chats/{chat_id}/suggestions/smart-replies")
async def suggest_smart_replies(chat_id: str, payload: dict = Body(default={})):
    return await create_suggestions(chat_id, payload, "smart_reply")


@router.post("/chats/{chat_id}/suggestions/story-choices")
async def suggest_story_choices(chat_id: str, payload: dict = Body(default={})):
    return await create_suggestions(chat_id, payload, "story_choice")


@router.get("/chats/{chat_id}/suggestions")
def list_story_suggestions(chat_id: str):
    load_chat(chat_id)
    return database.fetch_all(
        """SELECT * FROM story_suggestions WHERE chat_id=?
        ORDER BY created_at DESC, rowid DESC LIMIT 30""",
        (chat_id,),
    )


@router.delete("/suggestions/{suggestion_id}", status_code=204)
def delete_story_suggestion(suggestion_id: str):
    if not database.execute("DELETE FROM story_suggestions WHERE id=?", (suggestion_id,)):
        raise HTTPException(status_code=404, detail="Suggestion not found")
    return None
