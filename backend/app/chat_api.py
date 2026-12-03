from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import Response

from . import database

router = APIRouter(prefix="/api", tags=["chat-management"])


def initialize_chat_schema() -> None:
    with database.connect() as connection:
        connection.executescript("""
        CREATE TABLE IF NOT EXISTS chat_metadata (
            chat_id TEXT PRIMARY KEY REFERENCES chats(id) ON DELETE CASCADE,
            archived INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS message_bookmarks (
            message_id TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
            chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS chat_branches (
            id TEXT PRIMARY KEY,
            parent_chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
            child_chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
            fork_message_id TEXT REFERENCES messages(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        """)
        connection.commit()


def require_chat(chat_id: str) -> dict:
    item = database.fetch_one("SELECT * FROM chats WHERE id=?", (chat_id,))
    if not item:
        raise HTTPException(status_code=404, detail="Chat not found")
    return item


@router.patch("/chats/{chat_id}")
def update_chat(chat_id: str, payload: dict = Body(...)):
    chat = require_chat(chat_id)
    title = str(payload.get("title", chat["title"])).strip()
    if not title or len(title) > 100:
        raise HTTPException(status_code=422, detail="Chat title must contain 1–100 characters")
    database.execute(
        "UPDATE chats SET title=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
        (title, chat_id),
    )
    archived = payload.get("archived")
    if archived is not None:
        database.execute(
            """INSERT INTO chat_metadata(chat_id, archived, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(chat_id) DO UPDATE SET archived=excluded.archived, updated_at=CURRENT_TIMESTAMP""",
            (chat_id, int(bool(archived))),
        )
    return database.fetch_one(
        """SELECT chats.*, COALESCE(chat_metadata.archived, 0) AS archived
        FROM chats LEFT JOIN chat_metadata ON chat_metadata.chat_id=chats.id
        WHERE chats.id=?""",
        (chat_id,),
    )


@router.delete("/chats/{chat_id}", status_code=204)
def delete_chat(chat_id: str):
    require_chat(chat_id)
    database.execute("DELETE FROM chats WHERE id=?", (chat_id,))
    return None


@router.put("/messages/{message_id}")
def update_message(message_id: str, payload: dict = Body(...)):
    message = database.fetch_one("SELECT * FROM messages WHERE id=?", (message_id,))
    if not message:
        raise HTTPException(status_code=404, detail="Message not found")
    if message["role"] not in {"user", "assistant"}:
        raise HTTPException(status_code=400, detail="System messages cannot be edited")
    content = str(payload.get("content", "")).strip()
    if not content or len(content) > 12000:
        raise HTTPException(status_code=422, detail="Message must contain 1–12,000 characters")
    database.execute("UPDATE messages SET content=? WHERE id=?", (content, message_id))
    if bool(payload.get("truncate_after", False)):
        database.execute(
            """DELETE FROM messages WHERE chat_id=?
            AND rowid > (SELECT rowid FROM messages WHERE id=?)""",
            (message["chat_id"], message_id),
        )
    return database.fetch_one("SELECT * FROM messages WHERE id=?", (message_id,))


@router.delete("/messages/{message_id}", status_code=204)
def delete_message(message_id: str):
    message = database.fetch_one("SELECT * FROM messages WHERE id=?", (message_id,))
    if not message:
        raise HTTPException(status_code=404, detail="Message not found")
    database.execute("DELETE FROM messages WHERE id=?", (message_id,))
    return None


@router.post("/chats/{chat_id}/messages/{message_id}/bookmark")
def toggle_bookmark(chat_id: str, message_id: str):
    require_chat(chat_id)
    message = database.fetch_one(
        "SELECT id FROM messages WHERE id=? AND chat_id=?",
        (message_id, chat_id),
    )
    if not message:
        raise HTTPException(status_code=404, detail="Message not found in this Chat")
    existing = database.fetch_one("SELECT message_id FROM message_bookmarks WHERE message_id=?", (message_id,))
    if existing:
        database.execute("DELETE FROM message_bookmarks WHERE message_id=?", (message_id,))
        return {"message_id": message_id, "bookmarked": False}
    database.execute(
        "INSERT INTO message_bookmarks(message_id, chat_id) VALUES (?, ?)",
        (message_id, chat_id),
    )
    return {"message_id": message_id, "bookmarked": True}


@router.get("/chats/{chat_id}/bookmarks")
def list_bookmarks(chat_id: str):
    require_chat(chat_id)
    return database.fetch_all(
        """SELECT messages.* FROM message_bookmarks
        JOIN messages ON messages.id=message_bookmarks.message_id
        WHERE message_bookmarks.chat_id=? ORDER BY message_bookmarks.created_at DESC""",
        (chat_id,),
    )


@router.post("/chats/{chat_id}/branch", status_code=201)
def branch_chat(chat_id: str, payload: dict = Body(...)):
    parent = require_chat(chat_id)
    fork_message_id = str(payload.get("message_id", ""))
    messages = database.fetch_all(
        "SELECT * FROM messages WHERE chat_id=? ORDER BY created_at, rowid",
        (chat_id,),
    )
    ids = [item["id"] for item in messages]
    if fork_message_id not in ids:
        raise HTTPException(status_code=404, detail="Fork message does not belong to this Chat")
    boundary = ids.index(fork_message_id)
    branch_messages = messages[:boundary + 1]
    branch_id = str(uuid.uuid4())
    title = str(payload.get("title") or (parent["title"] + " (branch)"))[:100]
    database.execute(
        """INSERT INTO chats(id, plot_id, episode_id, chat_profile_id, title, model)
        VALUES (?, ?, ?, ?, ?, ?)""",
        (branch_id, parent["plot_id"], parent["episode_id"], parent["chat_profile_id"], title, parent["model"]),
    )
    remap = {}
    for message in branch_messages:
        new_id = str(uuid.uuid4())
        remap[message["id"]] = new_id
        database.execute(
            """INSERT INTO messages(id, chat_id, role, content, parent_message_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?)""",
            (new_id, branch_id, message["role"], message["content"],
             remap.get(message["parent_message_id"]), message["created_at"]),
        )
    database.execute(
        "INSERT INTO chat_branches(id, parent_chat_id, child_chat_id, fork_message_id) VALUES (?, ?, ?, ?)",
        (str(uuid.uuid4()), chat_id, branch_id, fork_message_id),
    )
    return database.fetch_one("SELECT * FROM chats WHERE id=?", (branch_id,))


@router.get("/chats/{chat_id}/export")
def export_chat(chat_id: str, format: str = Query(default="markdown")):
    chat = require_chat(chat_id)
    messages = database.fetch_all(
        "SELECT role, content, created_at FROM messages WHERE chat_id=? ORDER BY created_at, rowid",
        (chat_id,),
    )
    if format == "json":
        payload = {"chat": chat, "messages": messages, "exported_at": datetime.now(timezone.utc).isoformat()}
        body = json.dumps(payload, ensure_ascii=False, indent=2)
        media_type = "application/json; charset=utf-8"
        extension = "json"
    elif format == "txt":
        body = "\n\n".join(f"{item['role'].upper()}\n{item['content']}" for item in messages)
        media_type = "text/plain; charset=utf-8"
        extension = "txt"
    elif format == "markdown":
        body = "# " + chat["title"] + "\n\n" + "\n\n".join(
            f"**{item['role'].title()}**\n\n{item['content']}" for item in messages
        )
        media_type = "text/markdown; charset=utf-8"
        extension = "md"
    else:
        raise HTTPException(status_code=422, detail="Export format must be txt, markdown or json")
    filename = "".join(char for char in chat["title"] if char.isalnum() or char in " _-").strip() or "lore-chat"
    return Response(
        content=body,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}.{extension}"'},
    )


@router.post("/chats/import", status_code=201)
def import_chat(plot_id: str, payload: dict = Body(...)):
    if not database.fetch_one("SELECT id FROM plots WHERE id=?", (plot_id,)):
        raise HTTPException(status_code=404, detail="Target Plot not found")
    source_chat = payload.get("chat", {})
    messages = payload.get("messages", [])
    if not isinstance(messages, list) or len(messages) > 10000:
        raise HTTPException(status_code=422, detail="Invalid or oversized message list")
    chat_id = str(uuid.uuid4())
    title = str(source_chat.get("title", "Imported Story"))[:100] or "Imported Story"
    database.execute(
        "INSERT INTO chats(id, plot_id, title, model) VALUES (?, ?, ?, ?)",
        (chat_id, plot_id, title, str(source_chat.get("model", ""))),
    )
    for item in messages:
        role = str(item.get("role", ""))
        content = str(item.get("content", ""))
        if role not in {"user", "assistant"} or not content or len(content) > 12000:
            continue
        database.execute(
            "INSERT INTO messages(id, chat_id, role, content) VALUES (?, ?, ?, ?)",
            (str(uuid.uuid4()), chat_id, role, content),
        )
    return database.fetch_one("SELECT * FROM chats WHERE id=?", (chat_id,))
