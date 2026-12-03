from __future__ import annotations

import json
import uuid

from fastapi import APIRouter, Body, HTTPException

from . import database
from .services.memory_service import parse_candidate_json, retrieve_relevant_memories
from .services.ollama_service import chat_once

router = APIRouter(prefix="/api", tags=["memory"])


def initialize_memory_schema() -> None:
    with database.connect() as connection:
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(memories)").fetchall()}
        if "chat_profile_id" not in columns:
            connection.execute(
                "ALTER TABLE memories ADD COLUMN chat_profile_id TEXT REFERENCES chat_profiles(id) ON DELETE SET NULL"
            )
        connection.executescript("""
        CREATE INDEX IF NOT EXISTS idx_memories_profile_scope
            ON memories(plot_id, chat_id, chat_profile_id, priority);
        CREATE TABLE IF NOT EXISTS memory_candidates (
            id TEXT PRIMARY KEY,
            plot_id TEXT NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
            chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
            chat_profile_id TEXT REFERENCES chat_profiles(id) ON DELETE SET NULL,
            memory_type TEXT NOT NULL,
            content TEXT NOT NULL,
            character_id TEXT REFERENCES characters(id) ON DELETE SET NULL,
            source_message_id TEXT REFERENCES messages(id) ON DELETE SET NULL,
            confidence REAL NOT NULL DEFAULT 0.5,
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_memory_candidates_chat
            ON memory_candidates(chat_id, status, created_at);
        CREATE TABLE IF NOT EXISTS story_events (
            id TEXT PRIMARY KEY,
            plot_id TEXT NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
            chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            event_type TEXT NOT NULL DEFAULT 'story_event',
            source_message_id TEXT REFERENCES messages(id) ON DELETE SET NULL,
            occurred_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            importance INTEGER NOT NULL DEFAULT 50,
            verified INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS conversation_summaries (
            chat_id TEXT PRIMARY KEY REFERENCES chats(id) ON DELETE CASCADE,
            plot_id TEXT NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
            chat_profile_id TEXT REFERENCES chat_profiles(id) ON DELETE SET NULL,
            content TEXT NOT NULL DEFAULT '',
            last_message_id TEXT REFERENCES messages(id) ON DELETE SET NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS scene_states (
            chat_id TEXT PRIMARY KEY REFERENCES chats(id) ON DELETE CASCADE,
            plot_id TEXT NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
            state_json TEXT NOT NULL DEFAULT '{}',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS character_relationships (
            id TEXT PRIMARY KEY,
            plot_id TEXT NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
            chat_id TEXT REFERENCES chats(id) ON DELETE CASCADE,
            character_a_id TEXT NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
            character_b_id TEXT NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
            relationship_type TEXT NOT NULL DEFAULT 'Other',
            trust INTEGER NOT NULL DEFAULT 50,
            affection INTEGER NOT NULL DEFAULT 0,
            rivalry INTEGER NOT NULL DEFAULT 0,
            respect INTEGER NOT NULL DEFAULT 50,
            status TEXT NOT NULL DEFAULT 'Unknown',
            history TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(plot_id, chat_id, character_a_id, character_b_id)
        );
        """)
        connection.commit()


def get_chat(chat_id: str) -> dict:
    chat = database.fetch_one("SELECT * FROM chats WHERE id=?", (chat_id,))
    if not chat:
        raise HTTPException(status_code=404, detail="Chat not found")
    return chat


def get_scoped_memories(chat: dict) -> list[dict]:
    return database.fetch_all(
        """SELECT * FROM memories
        WHERE plot_id=?
          AND (chat_id=? OR chat_id IS NULL)
          AND (chat_profile_id=? OR chat_profile_id IS NULL)
        ORDER BY pinned DESC, priority DESC, created_at DESC""",
        (chat["plot_id"], chat["id"], chat["chat_profile_id"]),
    )


@router.get("/chats/{chat_id}/memories")
def list_chat_memories(chat_id: str):
    chat = get_chat(chat_id)
    return get_scoped_memories(chat)


@router.post("/chats/{chat_id}/memories", status_code=201)
def create_chat_memory(chat_id: str, payload: dict = Body(...)):
    chat = get_chat(chat_id)
    content = str(payload.get("content", "")).strip()
    memory_type = str(payload.get("memory_type", "story_fact")).strip()
    if not content:
        raise HTTPException(status_code=422, detail="Memory content cannot be empty")
    if len(content) > 4000:
        raise HTTPException(status_code=413, detail="Memory content exceeds 4,000 characters")
    character_id = payload.get("character_id")
    if character_id and not database.fetch_one(
        "SELECT id FROM characters WHERE id=? AND plot_id=?",
        (character_id, chat["plot_id"]),
    ):
        raise HTTPException(status_code=400, detail="Character does not belong to this Plot")
    source_message_id = payload.get("source_message_id")
    if source_message_id and not database.fetch_one(
        "SELECT id FROM messages WHERE id=? AND chat_id=?",
        (source_message_id, chat_id),
    ):
        raise HTTPException(status_code=400, detail="Source message does not belong to this Chat")
    pinned = bool(payload.get("pinned", False))
    verified = bool(payload.get("verified", False))
    memory_id = str(uuid.uuid4())
    database.execute(
        """INSERT INTO memories
        (id, plot_id, chat_id, chat_profile_id, character_id, memory_type, content,
         source_message_id, priority, confidence, pinned, verified)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (memory_id, chat["plot_id"], chat_id, chat["chat_profile_id"], character_id,
         memory_type, content, source_message_id, int(payload.get("priority", 50)),
         max(0.0, min(1.0, float(payload.get("confidence", 1.0)))),
         int(pinned), int(verified)),
    )
    return database.fetch_one("SELECT * FROM memories WHERE id=?", (memory_id,))


@router.put("/memories/{memory_id}")
def update_memory(memory_id: str, payload: dict = Body(...)):
    memory = database.fetch_one("SELECT * FROM memories WHERE id=?", (memory_id,))
    if not memory:
        raise HTTPException(status_code=404, detail="Memory not found")
    content = str(payload.get("content", memory["content"])).strip()
    if not content or len(content) > 4000:
        raise HTTPException(status_code=422, detail="Memory content must contain 1–4,000 characters")
    database.execute(
        """UPDATE memories SET content=?, memory_type=?, priority=?, confidence=?, pinned=?, verified=?
        WHERE id=?""",
        (content, str(payload.get("memory_type", memory["memory_type"])),
         max(0, min(100, int(payload.get("priority", memory["priority"])))),
         max(0.0, min(1.0, float(payload.get("confidence", memory["confidence"])))),
         int(payload.get("pinned", memory["pinned"])),
         int(payload.get("verified", memory["verified"])), memory_id),
    )
    return database.fetch_one("SELECT * FROM memories WHERE id=?", (memory_id,))


@router.delete("/memories/{memory_id}", status_code=204)
def delete_memory(memory_id: str):
    if not database.execute("DELETE FROM memories WHERE id=?", (memory_id,)):
        raise HTTPException(status_code=404, detail="Memory not found")
    return None


@router.post("/chats/{chat_id}/memories/retrieve")
def retrieve_chat_memories(chat_id: str, payload: dict = Body(...)):
    chat = get_chat(chat_id)
    query = str(payload.get("query", ""))
    limit = max(1, min(20, int(payload.get("limit", 8))))
    return retrieve_relevant_memories(get_scoped_memories(chat), query, limit)


@router.post("/chats/{chat_id}/memories/extract")
async def extract_memory_candidates(chat_id: str, payload: dict = Body(...)):
    chat = get_chat(chat_id)
    model = str(payload.get("model") or chat["model"]).strip()
    if not model:
        raise HTTPException(status_code=400, detail="Select an installed utility model first")
    history = database.fetch_all(
        """SELECT id, role, content FROM messages WHERE chat_id=?
        ORDER BY created_at DESC, rowid DESC LIMIT 16""",
        (chat_id,),
    )
    history.reverse()
    if not history:
        raise HTTPException(status_code=400, detail="There are no messages to analyze")
    source_message_id = next(
        (item["id"] for item in reversed(history) if item["role"] == "assistant"),
        history[-1]["id"],
    )
    prompt = {
        "role": "system",
        "content": (
            "Extract only durable facts explicitly established in the story transcript. "
            "Never invent, guess, infer certainty, or turn character examples into story events. "
            "Return JSON only as an array of objects with keys memory_type, content, character_name, confidence. "
            "Return at most 5 items. If no reliable durable facts exist, return []. "
            "Use concise facts, not a summary. Confidence must be between 0 and 1."
        ),
    }
    transcript = "\n".join(f"{item['role'].upper()}: {item['content']}" for item in history)
    try:
        raw = await chat_once(model, [prompt, {"role": "user", "content": transcript}], {"num_ctx": 4096, "temperature": 0.1})
        candidates = parse_candidate_json(raw)
    except (ValueError, json.JSONDecodeError) as error:
        raise HTTPException(status_code=502, detail="The utility model returned invalid memory data") from error
    saved = []
    for candidate in candidates[:5]:
        text = str(candidate.get("content", "")).strip()
        if not text or len(text) > 4000:
            continue
        character_id = None
        character_name = str(candidate.get("character_name", "")).strip()
        if character_name:
            found = database.fetch_one(
                "SELECT id FROM characters WHERE plot_id=? AND name=? COLLATE NOCASE",
                (chat["plot_id"], character_name),
            )
            character_id = found["id"] if found else None
        confidence = max(0.0, min(1.0, float(candidate.get("confidence", 0.5))))
        candidate_id = str(uuid.uuid4())
        database.execute(
            """INSERT INTO memory_candidates
            (id, plot_id, chat_id, chat_profile_id, memory_type, content, character_id,
             source_message_id, confidence, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')""",
            (candidate_id, chat["plot_id"], chat_id, chat["chat_profile_id"],
             str(candidate.get("memory_type", "story_fact"))[:50], text, character_id,
             source_message_id, confidence),
        )
        saved.append(database.fetch_one("SELECT * FROM memory_candidates WHERE id=?", (candidate_id,)))
    return {"candidates": saved, "count": len(saved)}


@router.get("/chats/{chat_id}/memory-candidates")
def list_memory_candidates(chat_id: str):
    get_chat(chat_id)
    return database.fetch_all(
        "SELECT * FROM memory_candidates WHERE chat_id=? AND status='pending' ORDER BY created_at DESC",
        (chat_id,),
    )


@router.post("/memory-candidates/{candidate_id}/approve", status_code=201)
def approve_memory_candidate(candidate_id: str):
    candidate = database.fetch_one("SELECT * FROM memory_candidates WHERE id=?", (candidate_id,))
    if not candidate:
        raise HTTPException(status_code=404, detail="Memory candidate not found")
    if candidate["status"] != "pending":
        raise HTTPException(status_code=409, detail="Memory candidate has already been reviewed")
    memory_id = str(uuid.uuid4())
    database.execute(
        """INSERT INTO memories
        (id, plot_id, chat_id, chat_profile_id, character_id, memory_type, content,
         source_message_id, priority, confidence, pinned, verified)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 60, ?, 0, 0)""",
        (memory_id, candidate["plot_id"], candidate["chat_id"], candidate["chat_profile_id"],
         candidate["character_id"], candidate["memory_type"], candidate["content"],
         candidate["source_message_id"], candidate["confidence"]),
    )
    database.execute("UPDATE memory_candidates SET status='approved' WHERE id=?", (candidate_id,))
    if candidate["memory_type"] in {"story_event", "important_event"}:
        database.execute(
            """INSERT INTO story_events(id, plot_id, chat_id, title, description, source_message_id, importance, verified)
            VALUES (?, ?, ?, ?, ?, ?, 60, 0)""",
            (str(uuid.uuid4()), candidate["plot_id"], candidate["chat_id"],
             candidate["content"][:100], candidate["content"], candidate["source_message_id"]),
        )
    return database.fetch_one("SELECT * FROM memories WHERE id=?", (memory_id,))


@router.delete("/memory-candidates/{candidate_id}", status_code=204)
def discard_memory_candidate(candidate_id: str):
    if not database.execute(
        "UPDATE memory_candidates SET status='rejected' WHERE id=? AND status='pending'",
        (candidate_id,),
    ):
        raise HTTPException(status_code=404, detail="Pending memory candidate not found")
    return None


@router.get("/chats/{chat_id}/timeline")
def list_timeline(chat_id: str):
    get_chat(chat_id)
    return database.fetch_all(
        "SELECT * FROM story_events WHERE chat_id=? ORDER BY occurred_at, rowid",
        (chat_id,),
    )


@router.post("/chats/{chat_id}/timeline", status_code=201)
def create_timeline_event(chat_id: str, payload: dict = Body(...)):
    chat = get_chat(chat_id)
    title = str(payload.get("title", "")).strip()
    if not title:
        raise HTTPException(status_code=422, detail="Timeline event title is required")
    source_id = payload.get("source_message_id")
    if source_id and not database.fetch_one(
        "SELECT id FROM messages WHERE id=? AND chat_id=?", (source_id, chat_id)
    ):
        raise HTTPException(status_code=400, detail="Source message does not belong to this Chat")
    event_id = str(uuid.uuid4())
    database.execute(
        """INSERT INTO story_events
        (id, plot_id, chat_id, title, description, event_type, source_message_id, importance, verified)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (event_id, chat["plot_id"], chat_id, title, str(payload.get("description", "")),
         str(payload.get("event_type", "story_event")), source_id,
         max(0, min(100, int(payload.get("importance", 50)))), int(bool(payload.get("verified", False)))),
    )
    return database.fetch_one("SELECT * FROM story_events WHERE id=?", (event_id,))


@router.get("/chats/{chat_id}/summary")
def get_chat_summary(chat_id: str):
    chat = get_chat(chat_id)
    summary = database.fetch_one("SELECT * FROM conversation_summaries WHERE chat_id=?", (chat_id,))
    return summary or {"chat_id": chat_id, "plot_id": chat["plot_id"], "content": "", "last_message_id": None}


@router.put("/chats/{chat_id}/summary")
def save_chat_summary(chat_id: str, payload: dict = Body(...)):
    chat = get_chat(chat_id)
    content = str(payload.get("content", "")).strip()
    if len(content) > 12000:
        raise HTTPException(status_code=413, detail="Summary exceeds 12,000 characters")
    last_id = payload.get("last_message_id")
    if last_id and not database.fetch_one(
        "SELECT id FROM messages WHERE id=? AND chat_id=?", (last_id, chat_id)
    ):
        raise HTTPException(status_code=400, detail="Summary checkpoint does not belong to this Chat")
    with database.connect() as connection:
        connection.execute(
            """INSERT INTO conversation_summaries(chat_id, plot_id, chat_profile_id, content, last_message_id, updated_at)
            VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(chat_id) DO UPDATE SET content=excluded.content,
            last_message_id=excluded.last_message_id, updated_at=CURRENT_TIMESTAMP""",
            (chat_id, chat["plot_id"], chat["chat_profile_id"], content, last_id),
        )
        connection.commit()
    return get_chat_summary(chat_id)


@router.get("/chats/{chat_id}/scene-state")
def get_scene_state(chat_id: str):
    chat = get_chat(chat_id)
    row = database.fetch_one("SELECT state_json, updated_at FROM scene_states WHERE chat_id=?", (chat_id,))
    return {"chat_id": chat_id, "state": json.loads(row["state_json"]) if row else {}, "updated_at": row["updated_at"] if row else None}


@router.put("/chats/{chat_id}/scene-state")
def save_scene_state(chat_id: str, payload: dict = Body(...)):
    chat = get_chat(chat_id)
    encoded = json.dumps(payload, ensure_ascii=False)
    if len(encoded) > 20000:
        raise HTTPException(status_code=413, detail="Scene state is too large")
    with database.connect() as connection:
        connection.execute(
            """INSERT INTO scene_states(chat_id, plot_id, state_json, updated_at)
            VALUES (?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(chat_id) DO UPDATE SET state_json=excluded.state_json, updated_at=CURRENT_TIMESTAMP""",
            (chat_id, chat["plot_id"], encoded),
        )
        connection.commit()
    return get_scene_state(chat_id)


@router.get("/chats/{chat_id}/relationships")
def list_relationships(chat_id: str):
    chat = get_chat(chat_id)
    return database.fetch_all(
        """SELECT r.*, a.name AS character_a_name, b.name AS character_b_name
        FROM character_relationships r
        JOIN characters a ON a.id=r.character_a_id
        JOIN characters b ON b.id=r.character_b_id
        WHERE r.plot_id=? AND (r.chat_id=? OR r.chat_id IS NULL)
        ORDER BY a.name, b.name""",
        (chat["plot_id"], chat_id),
    )


@router.post("/chats/{chat_id}/relationships", status_code=201)
def upsert_relationship(chat_id: str, payload: dict = Body(...)):
    chat = get_chat(chat_id)
    a_id = str(payload.get("character_a_id", ""))
    b_id = str(payload.get("character_b_id", ""))
    if not a_id or not b_id or a_id == b_id:
        raise HTTPException(status_code=422, detail="Choose two different characters")
    for character_id in (a_id, b_id):
        if not database.fetch_one("SELECT id FROM characters WHERE id=? AND plot_id=?", (character_id, chat["plot_id"])):
            raise HTTPException(status_code=400, detail="Both characters must belong to this Plot")
    relationship_id = str(uuid.uuid4())
    values = (
        chat["plot_id"], chat_id, a_id, b_id,
        str(payload.get("relationship_type", "Other")),
        max(0, min(100, int(payload.get("trust", 50)))),
        max(0, min(100, int(payload.get("affection", 0)))),
        max(0, min(100, int(payload.get("rivalry", 0)))),
        max(0, min(100, int(payload.get("respect", 50)))),
        str(payload.get("status", "Unknown")), str(payload.get("history", "")),
    )
    with database.connect() as connection:
        existing = connection.execute(
            """SELECT id FROM character_relationships
            WHERE plot_id=? AND chat_id=? AND character_a_id=? AND character_b_id=?""",
            (chat["plot_id"], chat_id, a_id, b_id),
        ).fetchone()
        if existing:
            relationship_id = existing["id"]
            connection.execute(
                """UPDATE character_relationships SET relationship_type=?, trust=?, affection=?,
                rivalry=?, respect=?, status=?, history=?, updated_at=CURRENT_TIMESTAMP WHERE id=?""",
                (values[4], values[5], values[6], values[7], values[8], values[9], values[10], relationship_id),
            )
        else:
            connection.execute(
                """INSERT INTO character_relationships
                (id, plot_id, chat_id, character_a_id, character_b_id, relationship_type,
                trust, affection, rivalry, respect, status, history)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (relationship_id, *values),
            )
        connection.commit()
    return database.fetch_one("SELECT * FROM character_relationships WHERE id=?", (relationship_id,))
