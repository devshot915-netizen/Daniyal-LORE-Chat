from __future__ import annotations

import json
import secrets
import uuid
from datetime import datetime

from fastapi import APIRouter, Body, HTTPException

from . import database
from .services.local_ai_service import chat_once

router = APIRouter(prefix="/api", tags=["story-plugins"])

QUEST_STATUSES = {"Available", "Active", "Completed", "Failed", "Abandoned"}
DIARY_STATUSES = {"draft", "approved", "rejected"}
ENDING_STATUSES = {"suggested", "accepted", "rejected"}


def initialize_plugin_schema() -> None:
    with database.connect() as connection:
        connection.executescript("""
        CREATE TABLE IF NOT EXISTS quests (
            id TEXT PRIMARY KEY,
            plot_id TEXT NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
            chat_id TEXT REFERENCES chats(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            objective TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'Available',
            progress INTEGER NOT NULL DEFAULT 0,
            progress_max INTEGER NOT NULL DEFAULT 1,
            rewards_json TEXT NOT NULL DEFAULT '[]',
            difficulty TEXT NOT NULL DEFAULT 'Normal',
            assigned_character_id TEXT REFERENCES characters(id) ON DELETE SET NULL,
            creation_event TEXT NOT NULL DEFAULT '',
            completion_event TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS quest_candidates (
            id TEXT PRIMARY KEY,
            plot_id TEXT NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
            chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
            candidate_json TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS world_clocks (
            chat_id TEXT PRIMARY KEY REFERENCES chats(id) ON DELETE CASCADE,
            plot_id TEXT NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
            clock_json TEXT NOT NULL DEFAULT '{}',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS dice_rolls (
            id TEXT PRIMARY KEY,
            plot_id TEXT NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
            chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
            natural_roll INTEGER NOT NULL,
            bonus INTEGER NOT NULL DEFAULT 0,
            total INTEGER NOT NULL,
            threshold INTEGER NOT NULL,
            outcome TEXT NOT NULL,
            reason TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS text_messages (
            id TEXT PRIMARY KEY,
            plot_id TEXT NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
            chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
            from_character_id TEXT REFERENCES characters(id) ON DELETE SET NULL,
            to_character_id TEXT REFERENCES characters(id) ON DELETE SET NULL,
            sender_type TEXT NOT NULL DEFAULT 'character',
            content TEXT NOT NULL,
            is_read INTEGER NOT NULL DEFAULT 0,
            synced_to_story INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS diary_entries (
            id TEXT PRIMARY KEY,
            plot_id TEXT NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
            chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
            character_id TEXT NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
            entry_date TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL DEFAULT '',
            content TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'draft',
            is_private INTEGER NOT NULL DEFAULT 1,
            source_message_id TEXT REFERENCES messages(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS tier_lists (
            id TEXT PRIMARY KEY,
            plot_id TEXT NOT NULL UNIQUE REFERENCES plots(id) ON DELETE CASCADE,
            title TEXT NOT NULL DEFAULT 'Character Rankings',
            levels_json TEXT NOT NULL DEFAULT '["S","A","B","C","D"]',
            promotion_rules TEXT NOT NULL DEFAULT '',
            demotion_rules TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS tier_assignments (
            id TEXT PRIMARY KEY,
            tier_list_id TEXT NOT NULL REFERENCES tier_lists(id) ON DELETE CASCADE,
            character_id TEXT NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
            tier_name TEXT NOT NULL,
            position INTEGER NOT NULL DEFAULT 0,
            reason TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(tier_list_id, character_id)
        );
        CREATE TABLE IF NOT EXISTS event_cuts (
            id TEXT PRIMARY KEY,
            plot_id TEXT NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
            chat_id TEXT REFERENCES chats(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            trigger_text TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            media_id TEXT NOT NULL REFERENCES media(id) ON DELETE CASCADE,
            unlocked INTEGER NOT NULL DEFAULT 0,
            unlocked_at TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS story_endings (
            id TEXT PRIMARY KEY,
            plot_id TEXT NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
            chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            content TEXT NOT NULL,
            epilogue TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'suggested',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            reviewed_at TEXT
        );
        CREATE TABLE IF NOT EXISTS info_box_settings (
            plot_id TEXT PRIMARY KEY REFERENCES plots(id) ON DELETE CASCADE,
            fields_json TEXT NOT NULL DEFAULT '{}',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        """)
        connection.commit()


def require_chat(chat_id: str) -> dict:
    item = database.fetch_one("SELECT * FROM chats WHERE id=?", (chat_id,))
    if not item:
        raise HTTPException(status_code=404, detail="Chat not found")
    return item


def require_plugin(plot_id: str, plugin: str) -> None:
    row = database.fetch_one(
        "SELECT data_json FROM plot_sections WHERE plot_id=? AND section='plugins'",
        (plot_id,),
    )
    config = json.loads(row["data_json"]) if row else {}
    if not config.get(plugin, False):
        raise HTTPException(status_code=409, detail=f"The {plugin.replace('_', ' ').title()} Plugin is disabled for this Plot")


def require_character(plot_id: str, character_id: str | None) -> None:
    if character_id and not database.fetch_one(
        "SELECT id FROM characters WHERE id=? AND plot_id=?",
        (character_id, plot_id),
    ):
        raise HTTPException(status_code=400, detail="Character does not belong to this Plot")


def get_chat_history(chat_id: str, limit: int = 20) -> list[dict]:
    items = database.fetch_all(
        "SELECT id, role, content FROM messages WHERE chat_id=? ORDER BY rowid DESC LIMIT ?",
        (chat_id, limit),
    )
    items.reverse()
    return items


@router.get("/plots/{plot_id}/info-box-settings")
def get_info_box_settings(plot_id: str):
    if not database.fetch_one("SELECT id FROM plots WHERE id=?", (plot_id,)):
        raise HTTPException(status_code=404, detail="Plot not found")
    row = database.fetch_one("SELECT fields_json FROM info_box_settings WHERE plot_id=?", (plot_id,))
    defaults = {
        "date": True, "time": True, "location": True, "weather": True, "current_scene": True,
        "mood": True, "condition": True, "outfit": True, "pose": True, "current_goal": True,
        "relationship": True, "inner_thoughts": False, "inventory": True
    }
    return {"fields": json.loads(row["fields_json"]) if row else defaults}


@router.put("/plots/{plot_id}/info-box-settings")
def save_info_box_settings(plot_id: str, payload: dict = Body(...)):
    if not database.fetch_one("SELECT id FROM plots WHERE id=?", (plot_id,)):
        raise HTTPException(status_code=404, detail="Plot not found")
    allowed = {
        "date", "time", "location", "weather", "current_scene", "mood", "condition",
        "outfit", "pose", "current_goal", "relationship", "inner_thoughts", "inventory"
    }
    fields = {key: bool(payload.get(key, False)) for key in allowed}
    encoded = json.dumps(fields)
    with database.connect() as connection:
        connection.execute(
            """INSERT INTO info_box_settings(plot_id, fields_json, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(plot_id) DO UPDATE SET fields_json=excluded.fields_json, updated_at=CURRENT_TIMESTAMP""",
            (plot_id, encoded),
        )
        connection.commit()
    return {"fields": fields}


@router.get("/chats/{chat_id}/quests")
def list_quests(chat_id: str):
    chat = require_chat(chat_id)
    require_plugin(chat["plot_id"], "quest")
    return database.fetch_all(
        """SELECT quests.*, characters.name AS assigned_character_name FROM quests
        LEFT JOIN characters ON characters.id=quests.assigned_character_id
        WHERE quests.plot_id=? AND (quests.chat_id=? OR quests.chat_id IS NULL)
        ORDER BY quests.created_at DESC""",
        (chat["plot_id"], chat_id),
    )


@router.post("/chats/{chat_id}/quests", status_code=201)
def create_quest(chat_id: str, payload: dict = Body(...)):
    chat = require_chat(chat_id)
    require_plugin(chat["plot_id"], "quest")
    title = str(payload.get("title", "")).strip()
    if not title:
        raise HTTPException(status_code=422, detail="Quest title is required")
    require_character(chat["plot_id"], payload.get("assigned_character_id"))
    count = database.fetch_one("SELECT COUNT(*) AS count FROM quests WHERE plot_id=?", (chat["plot_id"],))["count"]
    if count >= 8:
        raise HTTPException(status_code=409, detail="This Plot already has eight initial quests")
    status = str(payload.get("status", "Available"))
    if status not in QUEST_STATUSES:
        raise HTTPException(status_code=422, detail="Invalid quest status")
    quest_id = str(uuid.uuid4())
    progress_max = max(1, min(100000, int(payload.get("progress_max", 1))))
    database.execute(
        """INSERT INTO quests
        (id, plot_id, chat_id, title, description, objective, status, progress, progress_max,
         rewards_json, difficulty, assigned_character_id, creation_event, completion_event)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (quest_id, chat["plot_id"], chat_id, title, str(payload.get("description", "")),
         str(payload.get("objective", "")), status, max(0, min(progress_max, int(payload.get("progress", 0)))),
         progress_max, json.dumps(payload.get("rewards", []), ensure_ascii=False),
         str(payload.get("difficulty", "Normal")), payload.get("assigned_character_id"),
         str(payload.get("creation_event", "")), str(payload.get("completion_event", ""))),
    )
    return database.fetch_one("SELECT * FROM quests WHERE id=?", (quest_id,))


@router.put("/quests/{quest_id}")
def update_quest(quest_id: str, payload: dict = Body(...)):
    quest = database.fetch_one("SELECT * FROM quests WHERE id=?", (quest_id,))
    if not quest:
        raise HTTPException(status_code=404, detail="Quest not found")
    require_plugin(quest["plot_id"], "quest")
    status = str(payload.get("status", quest["status"]))
    if status not in QUEST_STATUSES:
        raise HTTPException(status_code=422, detail="Invalid quest status")
    maximum = max(1, min(100000, int(payload.get("progress_max", quest["progress_max"]))))
    progress = max(0, min(maximum, int(payload.get("progress", quest["progress"]))))
    require_character(quest["plot_id"], payload.get("assigned_character_id", quest["assigned_character_id"]))
    database.execute(
        """UPDATE quests SET title=?, description=?, objective=?, status=?, progress=?, progress_max=?,
        rewards_json=?, difficulty=?, assigned_character_id=?, creation_event=?, completion_event=?,
        updated_at=CURRENT_TIMESTAMP WHERE id=?""",
        (str(payload.get("title", quest["title"])), str(payload.get("description", quest["description"])),
         str(payload.get("objective", quest["objective"])), status, progress, maximum,
         json.dumps(payload.get("rewards", json.loads(quest["rewards_json"])), ensure_ascii=False),
         str(payload.get("difficulty", quest["difficulty"])),
         payload.get("assigned_character_id", quest["assigned_character_id"]),
         str(payload.get("creation_event", quest["creation_event"])),
         str(payload.get("completion_event", quest["completion_event"])), quest_id),
    )
    return database.fetch_one("SELECT * FROM quests WHERE id=?", (quest_id,))


@router.delete("/quests/{quest_id}", status_code=204)
def delete_quest(quest_id: str):
    if not database.execute("DELETE FROM quests WHERE id=?", (quest_id,)):
        raise HTTPException(status_code=404, detail="Quest not found")
    return None


@router.post("/chats/{chat_id}/quests/suggest", status_code=201)
async def suggest_quest(chat_id: str, payload: dict = Body(...)):
    chat = require_chat(chat_id)
    require_plugin(chat["plot_id"], "quest")
    model = str(payload.get("model", chat["model"])).strip()
    if not model:
        raise HTTPException(status_code=400, detail="Choose a local utility model")
    transcript = "\n".join(f"{item['role']}: {item['content']}" for item in get_chat_history(chat_id, 18))
    prompt = [
        {"role": "system", "content": "Suggest at most one optional story quest grounded in the transcript. Return JSON only with title, description, objective, difficulty, rewards. Do not invent completed events. If no natural quest exists, return {}."},
        {"role": "user", "content": transcript}
    ]
    try:
        raw = await chat_once(model, prompt, {"num_ctx": 4096, "temperature": 0.2})
        candidate = json.loads(raw)
    except (ValueError, json.JSONDecodeError) as error:
        raise HTTPException(status_code=502, detail="The utility model returned invalid quest data") from error
    if not candidate or not candidate.get("title"):
        return {"suggestion": None, "message": "No grounded quest suggestion was produced"}
    candidate_id = str(uuid.uuid4())
    database.execute(
        "INSERT INTO quest_candidates(id, plot_id, chat_id, candidate_json) VALUES (?, ?, ?, ?)",
        (candidate_id, chat["plot_id"], chat_id, json.dumps(candidate, ensure_ascii=False)),
    )
    return {"id": candidate_id, "status": "pending", "candidate": candidate}


@router.get("/chats/{chat_id}/quest-suggestions")
def list_quest_suggestions(chat_id: str):
    get_chat = require_chat(chat_id)
    require_plugin(get_chat["plot_id"], "quest")
    return [
        {**item, "candidate": json.loads(item["candidate_json"])}
        for item in database.fetch_all(
            "SELECT * FROM quest_candidates WHERE chat_id=? AND status='pending' ORDER BY created_at DESC",
            (chat_id,),
        )
    ]


@router.post("/quest-suggestions/{candidate_id}/approve", status_code=201)
def approve_quest_suggestion(candidate_id: str):
    candidate = database.fetch_one("SELECT * FROM quest_candidates WHERE id=?", (candidate_id,))
    if not candidate or candidate["status"] != "pending":
        raise HTTPException(status_code=404, detail="Pending quest suggestion not found")
    data = json.loads(candidate["candidate_json"])
    quest = create_quest(candidate["chat_id"], data)
    database.execute("UPDATE quest_candidates SET status='approved' WHERE id=?", (candidate_id,))
    return quest


@router.delete("/quest-suggestions/{candidate_id}", status_code=204)
def reject_quest_suggestion(candidate_id: str):
    if not database.execute(
        "UPDATE quest_candidates SET status='rejected' WHERE id=? AND status='pending'",
        (candidate_id,),
    ):
        raise HTTPException(status_code=404, detail="Pending quest suggestion not found")
    return None


@router.get("/chats/{chat_id}/world-clock")
def get_world_clock(chat_id: str):
    chat = require_chat(chat_id)
    require_plugin(chat["plot_id"], "calendar")
    row = database.fetch_one("SELECT clock_json FROM world_clocks WHERE chat_id=?", (chat_id,))
    if row:
        clock = json.loads(row["clock_json"])
    else:
        setup_row = database.fetch_one(
            "SELECT data_json FROM plot_sections WHERE plot_id=? AND section='setup'",
            (chat["plot_id"],),
        )
        setup = json.loads(setup_row["data_json"]) if setup_row else {}
        clock = {
            "year": 1, "month": 1, "day": 1, "weekday": "Monday", "time": "09:00",
            "calendar_name": "World Calendar",
            "starting_date": setup.get("start_date", ""),
        }
    return {"chat_id": chat_id, "clock": clock}


@router.put("/chats/{chat_id}/world-clock")
def set_world_clock(chat_id: str, payload: dict = Body(...)):
    chat = require_chat(chat_id)
    require_plugin(chat["plot_id"], "calendar")
    try:
        year = max(1, min(999999, int(payload.get("year", 1))))
        month = max(1, min(12, int(payload.get("month", 1))))
        day = max(1, min(30, int(payload.get("day", 1))))
        time_value = str(payload.get("time", "09:00"))
        datetime.strptime(time_value, "%H:%M")
    except (TypeError, ValueError) as error:
        raise HTTPException(status_code=422, detail="Invalid in-world date or time") from error
    weekdays = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    weekday = str(payload.get("weekday", weekdays[(day - 1) % 7]))
    clock = {
        "year": year, "month": month, "day": day,
        "weekday": weekday, "time": time_value,
        "calendar_name": str(payload.get("calendar_name", "World Calendar")),
    }
    with database.connect() as connection:
        connection.execute(
            """INSERT INTO world_clocks(chat_id, plot_id, clock_json, updated_at)
            VALUES (?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(chat_id) DO UPDATE SET clock_json=excluded.clock_json, updated_at=CURRENT_TIMESTAMP""",
            (chat_id, chat["plot_id"], json.dumps(clock, ensure_ascii=False)),
        )
        connection.commit()
    return {"chat_id": chat_id, "clock": clock}


@router.post("/chats/{chat_id}/world-clock/advance")
def advance_world_clock(chat_id: str, payload: dict = Body(...)):
    chat = require_chat(chat_id)
    require_plugin(chat["plot_id"], "calendar")
    reason = str(payload.get("reason", "")).strip()
    minutes = int(payload.get("minutes", 0))
    if not reason or minutes < 0 or minutes > 10080:
        raise HTTPException(status_code=422, detail="Provide a reason and a time advance from 0 to 10,080 minutes")
    current = get_world_clock(chat_id)["clock"]
    weekdays = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    total = int(current["time"][:2]) * 60 + int(current["time"][3:]) + minutes
    days_passed, within_day = divmod(total, 1440)
    day_index = int(current["day"]) - 1 + days_passed
    month_index = int(current["month"]) - 1
    year = int(current["year"])
    while day_index >= 30:
        day_index -= 30
        month_index += 1
        if month_index >= 12:
            month_index = 0
            year += 1
    weekday_index = weekdays.index(current["weekday"]) if current["weekday"] in weekdays else 0
    weekday = weekdays[(weekday_index + days_passed) % 7]
    clock = {
        **current, "year": year, "month": month_index + 1, "day": day_index + 1,
        "weekday": weekday, "time": f"{within_day // 60:02d}:{within_day % 60:02d}",
        "last_advance_reason": reason,
    }
    return set_world_clock(chat_id, clock)


@router.post("/chats/{chat_id}/dice/d20", status_code=201)
def roll_d20(chat_id: str, payload: dict = Body(default={})):
    chat = require_chat(chat_id)
    require_plugin(chat["plot_id"], "dice")
    bonus = max(-100, min(100, int(payload.get("bonus", 0))))
    threshold = max(1, min(100, int(payload.get("threshold", 10))))
    natural = secrets.randbelow(20) + 1
    total = natural + bonus
    if natural == 20:
        outcome = "Critical Success"
    elif natural == 1:
        outcome = "Critical Failure"
    else:
        outcome = "Success" if total >= threshold else "Failure"
    roll_id = str(uuid.uuid4())
    database.execute(
        """INSERT INTO dice_rolls(id, plot_id, chat_id, natural_roll, bonus, total, threshold, outcome, reason)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (roll_id, chat["plot_id"], chat_id, natural, bonus, total, threshold, outcome, str(payload.get("reason", ""))),
    )
    return database.fetch_one("SELECT * FROM dice_rolls WHERE id=?", (roll_id,))


@router.get("/chats/{chat_id}/dice/history")
def dice_history(chat_id: str):
    chat = require_chat(chat_id)
    require_plugin(chat["plot_id"], "dice")
    return database.fetch_all("SELECT * FROM dice_rolls WHERE chat_id=? ORDER BY created_at DESC LIMIT 100", (chat_id,))


@router.get("/chats/{chat_id}/texts")
def list_text_messages(chat_id: str):
    chat = require_chat(chat_id)
    require_plugin(chat["plot_id"], "texting")
    return database.fetch_all(
        """SELECT text_messages.*, sender.name AS from_character_name, recipient.name AS to_character_name
        FROM text_messages
        LEFT JOIN characters sender ON sender.id=text_messages.from_character_id
        LEFT JOIN characters recipient ON recipient.id=text_messages.to_character_id
        WHERE text_messages.chat_id=? ORDER BY text_messages.created_at""",
        (chat_id,),
    )


@router.post("/chats/{chat_id}/texts", status_code=201)
def send_text_message(chat_id: str, payload: dict = Body(...)):
    chat = require_chat(chat_id)
    require_plugin(chat["plot_id"], "texting")
    sender_type = str(payload.get("sender_type", "character"))
    from_id = payload.get("from_character_id")
    to_id = payload.get("to_character_id")
    require_character(chat["plot_id"], from_id)
    require_character(chat["plot_id"], to_id)
    if sender_type not in {"player", "character"}:
        raise HTTPException(status_code=422, detail="Invalid message sender")
    if sender_type == "character" and not from_id:
        raise HTTPException(status_code=422, detail="A character sender is required")
    if not to_id:
        raise HTTPException(status_code=422, detail="A recipient character is required")
    text = str(payload.get("content", "")).strip()
    if not text or len(text) > 2000:
        raise HTTPException(status_code=422, detail="Text message must contain 1–2,000 characters")
    message_id = str(uuid.uuid4())
    database.execute(
        """INSERT INTO text_messages
        (id, plot_id, chat_id, from_character_id, to_character_id, sender_type, content, synced_to_story)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (message_id, chat["plot_id"], chat_id, from_id, to_id, sender_type, text,
         int(bool(payload.get("sync_to_story", False)))),
    )
    return database.fetch_one("SELECT * FROM text_messages WHERE id=?", (message_id,))


@router.post("/chats/{chat_id}/texts/{message_id}/read")
def mark_text_read(chat_id: str, message_id: str):
    require_chat(chat_id)
    if not database.execute(
        "UPDATE text_messages SET is_read=1 WHERE id=? AND chat_id=?",
        (message_id, chat_id),
    ):
        raise HTTPException(status_code=404, detail="Text message not found")
    return {"message_id": message_id, "is_read": True}


@router.get("/chats/{chat_id}/diary")
def list_diary_entries(chat_id: str):
    chat = require_chat(chat_id)
    require_plugin(chat["plot_id"], "diary")
    return database.fetch_all(
        """SELECT diary_entries.*, characters.name AS character_name FROM diary_entries
        JOIN characters ON characters.id=diary_entries.character_id
        WHERE diary_entries.chat_id=? ORDER BY diary_entries.created_at DESC""",
        (chat_id,),
    )


@router.post("/chats/{chat_id}/diary/generate", status_code=201)
async def generate_diary_entry(chat_id: str, payload: dict = Body(...)):
    chat = require_chat(chat_id)
    require_plugin(chat["plot_id"], "diary")
    character_id = str(payload.get("character_id", ""))
    require_character(chat["plot_id"], character_id)
    character = database.fetch_one("SELECT * FROM characters WHERE id=?", (character_id,))
    model = str(payload.get("model") or chat["model"]).strip()
    if not model:
        raise HTTPException(status_code=400, detail="Choose a local utility model")
    transcript = "\n".join(f"{item['role']}: {item['content']}" for item in get_chat_history(chat_id, 16))
    prompt = [
        {"role": "system", "content": "Write one private in-world diary draft from this character's perspective using only events and facts in the transcript. Do not invent new events, and do not write dialogue the character did not say. Return JSON only with title and content. This is private inner thought, not spoken dialogue."},
        {"role": "user", "content": f"Character: {character['name']}\nPersonality: {character['personality']}\nStory transcript:\n{transcript}"}
    ]
    try:
        result = json.loads(await chat_once(model, prompt, {"num_ctx": 4096, "temperature": 0.3}))
    except (ValueError, json.JSONDecodeError) as error:
        raise HTTPException(status_code=502, detail="The utility model returned invalid diary data") from error
    text = str(result.get("content", "")).strip()
    if not text:
        raise HTTPException(status_code=502, detail="The utility model returned an empty diary entry")
    entry_id = str(uuid.uuid4())
    database.execute(
        """INSERT INTO diary_entries
        (id, plot_id, chat_id, character_id, entry_date, title, content, status, is_private)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'draft', 1)""",
        (entry_id, chat["plot_id"], chat_id, character_id,
         str(payload.get("in_world_date", "")), str(result.get("title", "Private Diary"))[:100], text),
    )
    return database.fetch_one("SELECT * FROM diary_entries WHERE id=?", (entry_id,))


@router.put("/diary/{entry_id}")
def update_diary_entry(entry_id: str, payload: dict = Body(...)):
    entry = database.fetch_one("SELECT * FROM diary_entries WHERE id=?", (entry_id,))
    if not entry:
        raise HTTPException(status_code=404, detail="Diary entry not found")
    status = str(payload.get("status", entry["status"]))
    if status not in DIARY_STATUSES:
        raise HTTPException(status_code=422, detail="Invalid diary entry status")
    database.execute(
        "UPDATE diary_entries SET title=?, content=?, status=?, is_private=? WHERE id=?",
        (str(payload.get("title", entry["title"])), str(payload.get("content", entry["content"])),
         status, int(bool(payload.get("is_private", entry["is_private"]))), entry_id),
    )
    return database.fetch_one("SELECT * FROM diary_entries WHERE id=?", (entry_id,))


@router.get("/plots/{plot_id}/tier-list")
def get_tier_list(plot_id: str):
    require_plugin(plot_id, "tier_list")
    if not database.fetch_one("SELECT id FROM plots WHERE id=?", (plot_id,)):
        raise HTTPException(status_code=404, detail="Plot not found")
    row = database.fetch_one("SELECT * FROM tier_lists WHERE plot_id=?", (plot_id,))
    if not row:
        return {"plot_id": plot_id, "title": "Character Rankings", "levels": ["S", "A", "B", "C", "D"], "assignments": []}
    return {
        **row,
        "levels": json.loads(row["levels_json"]),
        "assignments": database.fetch_all(
            """SELECT tier_assignments.*, characters.name AS character_name FROM tier_assignments
            JOIN characters ON characters.id=tier_assignments.character_id
            WHERE tier_assignments.tier_list_id=? ORDER BY tier_name, position""",
            (row["id"],),
        ),
    }


@router.put("/plots/{plot_id}/tier-list")
def save_tier_list(plot_id: str, payload: dict = Body(...)):
    require_plugin(plot_id, "tier_list")
    if not database.fetch_one("SELECT id FROM plots WHERE id=?", (plot_id,)):
        raise HTTPException(status_code=404, detail="Plot not found")
    levels = payload.get("levels", ["S", "A", "B", "C", "D"])
    if not isinstance(levels, list) or not 1 <= len(levels) <= 5 or any(not str(item).strip() for item in levels):
        raise HTTPException(status_code=422, detail="A Tier List supports one to five named tiers")
    row = database.fetch_one("SELECT * FROM tier_lists WHERE plot_id=?", (plot_id,))
    item_id = row["id"] if row else str(uuid.uuid4())
    with database.connect() as connection:
        connection.execute(
            """INSERT INTO tier_lists(id, plot_id, title, levels_json, promotion_rules, demotion_rules)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(plot_id) DO UPDATE SET title=excluded.title, levels_json=excluded.levels_json,
            promotion_rules=excluded.promotion_rules, demotion_rules=excluded.demotion_rules, updated_at=CURRENT_TIMESTAMP""",
            (item_id, plot_id, str(payload.get("title", "Character Rankings")),
             json.dumps(levels, ensure_ascii=False), str(payload.get("promotion_rules", "")),
             str(payload.get("demotion_rules", ""))),
        )
        connection.commit()
    return get_tier_list(plot_id)


@router.put("/plots/{plot_id}/tier-list/assignments/{character_id}")
def set_tier_assignment(plot_id: str, character_id: str, payload: dict = Body(...)):
    require_plugin(plot_id, "tier_list")
    if not database.fetch_one("SELECT id FROM characters WHERE id=? AND plot_id=?", (character_id, plot_id)):
        raise HTTPException(status_code=404, detail="Character not found in this Plot")
    tier_list = database.fetch_one("SELECT * FROM tier_lists WHERE plot_id=?", (plot_id,))
    if not tier_list:
        raise HTTPException(status_code=404, detail="Create a Tier List first")
    tier_name = str(payload.get("tier_name", ""))
    if tier_name not in json.loads(tier_list["levels_json"]):
        raise HTTPException(status_code=422, detail="Unknown tier name")
    item_id = str(uuid.uuid4())
    with database.connect() as connection:
        existing = connection.execute(
            "SELECT id FROM tier_assignments WHERE tier_list_id=? AND character_id=?",
            (tier_list["id"], character_id),
        ).fetchone()
        if existing:
            item_id = existing["id"]
            connection.execute(
                "UPDATE tier_assignments SET tier_name=?, position=?, reason=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (tier_name, max(0, int(payload.get("position", 0))), str(payload.get("reason", "")), item_id),
            )
        else:
            connection.execute(
                "INSERT INTO tier_assignments(id, tier_list_id, character_id, tier_name, position, reason) VALUES (?, ?, ?, ?, ?, ?)",
                (item_id, tier_list["id"], character_id, tier_name, max(0, int(payload.get("position", 0))), str(payload.get("reason", ""))),
            )
        connection.commit()
    return database.fetch_one("SELECT * FROM tier_assignments WHERE id=?", (item_id,))


@router.post("/plots/{plot_id}/event-cuts", status_code=201)
def create_event_cut(plot_id: str, payload: dict = Body(...)):
    require_plugin(plot_id, "event_cuts")
    if not database.fetch_one("SELECT id FROM plots WHERE id=?", (plot_id,)):
        raise HTTPException(status_code=404, detail="Plot not found")
    media_id = str(payload.get("media_id", ""))
    media = database.fetch_one("SELECT * FROM media WHERE id=? AND plot_id=?", (media_id, plot_id))
    if not media:
        raise HTTPException(status_code=400, detail="Choose an image already stored in this Plot")
    title = str(payload.get("title", "")).strip()
    trigger = str(payload.get("trigger", "")).strip()
    if not title or not trigger:
        raise HTTPException(status_code=422, detail="Event Cut title and trigger are required")
    item_id = str(uuid.uuid4())
    database.execute(
        "INSERT INTO event_cuts(id, plot_id, title, trigger_text, description, media_id) VALUES (?, ?, ?, ?, ?, ?)",
        (item_id, plot_id, title, trigger, str(payload.get("description", "")), media_id),
    )
    return database.fetch_one("SELECT * FROM event_cuts WHERE id=?", (item_id,))


@router.get("/plots/{plot_id}/event-cuts")
def list_event_cuts(plot_id: str):
    require_plugin(plot_id, "event_cuts")
    if not database.fetch_one("SELECT id FROM plots WHERE id=?", (plot_id,)):
        raise HTTPException(status_code=404, detail="Plot not found")
    items = database.fetch_all(
        """SELECT event_cuts.*, media.relative_path FROM event_cuts
        JOIN media ON media.id=event_cuts.media_id WHERE event_cuts.plot_id=?
        ORDER BY event_cuts.created_at DESC""",
        (plot_id,),
    )
    for item in items:
        item["image_url"] = "/local-media/" + item["relative_path"]
    return items


@router.post("/event-cuts/{event_cut_id}/unlock")
def unlock_event_cut(event_cut_id: str):
    cut = database.fetch_one("SELECT * FROM event_cuts WHERE id=?", (event_cut_id,))
    if cut:
        require_plugin(cut["plot_id"], "event_cuts")
    if not cut:
        raise HTTPException(status_code=404, detail="Event Cut not found")
    database.execute(
        "UPDATE event_cuts SET unlocked=1, unlocked_at=CURRENT_TIMESTAMP WHERE id=?",
        (event_cut_id,),
    )
    return database.fetch_one("SELECT * FROM event_cuts WHERE id=?", (event_cut_id,))


@router.post("/chats/{chat_id}/endings/suggest", status_code=201)
async def suggest_story_ending(chat_id: str, payload: dict = Body(...)):
    chat = require_chat(chat_id)
    require_plugin(chat["plot_id"], "endings")
    model = str(payload.get("model") or chat["model"]).strip()
    if not model:
        raise HTTPException(status_code=400, detail="Choose a local utility model")
    transcript = "\n".join(f"{item['role']}: {item['content']}" for item in get_chat_history(chat_id, 25))
    prompt = [
        {"role": "system", "content": "Suggest a possible story ending only if the story transcript supports a natural conclusion. Return JSON only with title, content, epilogue. Do not claim the story is finished. Do not invent established past events. If no natural ending is appropriate, return {}."},
        {"role": "user", "content": transcript}
    ]
    try:
        result = json.loads(await chat_once(model, prompt, {"num_ctx": 4096, "temperature": 0.25}))
    except (ValueError, json.JSONDecodeError) as error:
        raise HTTPException(status_code=502, detail="The utility model returned invalid ending data") from error
    if not result or not str(result.get("content", "")).strip():
        raise HTTPException(status_code=409, detail="The story is not ready for a grounded ending suggestion")
    ending_id = str(uuid.uuid4())
    database.execute(
        """INSERT INTO story_endings(id, plot_id, chat_id, title, content, epilogue, status)
        VALUES (?, ?, ?, ?, ?, ?, 'suggested')""",
        (ending_id, chat["plot_id"], chat_id, str(result.get("title", "Suggested Ending"))[:120],
         str(result["content"]), str(result.get("epilogue", ""))),
    )
    return database.fetch_one("SELECT * FROM story_endings WHERE id=?", (ending_id,))


@router.get("/chats/{chat_id}/endings")
def list_story_endings(chat_id: str):
    chat = require_chat(chat_id)
    require_plugin(chat["plot_id"], "endings")
    return database.fetch_all("SELECT * FROM story_endings WHERE chat_id=? ORDER BY created_at DESC", (chat_id,))


@router.post("/endings/{ending_id}/review")
def review_story_ending(ending_id: str, payload: dict = Body(...)):
    ending = database.fetch_one("SELECT * FROM story_endings WHERE id=?", (ending_id,))
    if not ending:
        raise HTTPException(status_code=404, detail="Ending suggestion not found")
    decision = str(payload.get("decision", ""))
    if decision not in {"accept", "reject", "continue"}:
        raise HTTPException(status_code=422, detail="Decision must be accept, reject or continue")
    status = {"accept": "accepted", "reject": "rejected", "continue": "suggested"}[decision]
    database.execute(
        "UPDATE story_endings SET status=?, reviewed_at=CURRENT_TIMESTAMP WHERE id=?",
        (status, ending_id),
    )
    return database.fetch_one("SELECT * FROM story_endings WHERE id=?", (ending_id,))
