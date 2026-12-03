from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

import httpx
from fastapi import Body, Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import database
from .creator_api import router as creator_router, initialize_creator_schema
from .memory_api import router as memory_router, initialize_memory_schema
from .chat_api import router as chat_router, initialize_chat_schema
from .plugins_api import router as plugins_router, initialize_plugin_schema
from .local_ai_api import router as local_ai_router
from .admin_api import router as admin_router, initialize_admin_schema, require_admin
from .suggestion_api import router as suggestion_router, initialize_suggestion_schema
from .schemas import ChatCreate, ChatProfileCreate, CharacterCreate, EpisodeCreate, PlotCreate, SourcebookCreate, SourcebookEntryCreate, UserMessageCreate
from .services.local_ai_service import discover_all_models, initialize_local_ai_schema, stream_chat
from .services.prompt_builder import build_system_prompt
from .services.memory_service import retrieve_relevant_memories
from .services.anti_repetition import is_repetitive
from .services.sourcebook import retrieve_entries

app = FastAPI(title="LORE Chat Local API", version="0.2.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:8000", "http://localhost:8000"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type"],
)
app.include_router(creator_router)
app.include_router(memory_router)
app.include_router(chat_router)
app.include_router(plugins_router)
app.include_router(suggestion_router)
app.include_router(local_ai_router)
app.include_router(admin_router)

ROOT_DIR = Path(__file__).resolve().parents[2]
WEB_DIR = ROOT_DIR / "web"


@app.on_event("startup")
def on_startup() -> None:
    database.initialize_database()
    initialize_creator_schema()
    initialize_memory_schema()
    initialize_chat_schema()
    initialize_plugin_schema()
    initialize_suggestion_schema()
    initialize_local_ai_schema()
    initialize_admin_schema()






@app.get("/api/models/config")
def get_model_config():
    values = {row["key"]: row["value"] for row in database.fetch_all(
        "SELECT key, value FROM app_settings WHERE key IN ('primary_model', 'utility_model', 'default_context_length')"
    )}
    return {
        "primary_model": values.get("primary_model", ""),
        "utility_model": values.get("utility_model", ""),
        "default_context_length": int(values.get("default_context_length", "4096")),
    }


@app.put("/api/models/config")
def save_model_config(payload: dict = Body(...), admin: dict = Depends(require_admin)):
    primary = str(payload.get("primary_model", "")).strip()
    utility = str(payload.get("utility_model", "")).strip()
    context = int(payload.get("default_context_length", 4096))
    if context not in (4096, 8192):
        raise HTTPException(status_code=422, detail="Default context must be 4096 or 8192 tokens")
    with database.connect() as connection:
        connection.executemany(
            """INSERT INTO app_settings(key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value""",
            [
                ("primary_model", primary),
                ("utility_model", utility),
                ("default_context_length", str(context)),
            ],
        )
        connection.commit()
    return get_model_config()


@app.get("/api/profile")
def get_local_profile():
    values = {row["key"]: row["value"] for row in database.fetch_all(
        "SELECT key, value FROM app_settings WHERE key IN ('profile_name', 'profile_bio')"
    )}
    return {"name": values.get("profile_name", "Storyteller"), "bio": values.get("profile_bio", "")}


@app.put("/api/profile")
def save_local_profile(payload: dict):
    name = str(payload.get("name", "Storyteller")).strip()[:40] or "Storyteller"
    bio = str(payload.get("bio", ""))[:1000]
    with database.connect() as connection:
        connection.executemany(
            """INSERT INTO app_settings(key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value=excluded.value""",
            [("profile_name", name), ("profile_bio", bio)],
        )
        connection.commit()
    return {"name": name, "bio": bio}


@app.get("/api/discover")
def get_local_discover():
    return database.fetch_all(
        """SELECT plots.*,
        (SELECT COUNT(*) FROM chats WHERE chats.plot_id=plots.id) AS chat_count,
        (SELECT COUNT(*) FROM messages JOIN chats ON chats.id=messages.chat_id
         WHERE chats.plot_id=plots.id) AS message_count
        FROM plots
        ORDER BY chat_count DESC, plots.updated_at DESC"""
    )


@app.get("/api/creator/stats")
def get_local_creator_stats():
    return {
        "plots": database.fetch_one("SELECT COUNT(*) AS count FROM plots")["count"],
        "characters": database.fetch_one("SELECT COUNT(*) AS count FROM characters")["count"],
        "chat_profiles": database.fetch_one("SELECT COUNT(*) AS count FROM chat_profiles")["count"],
        "chats": database.fetch_one("SELECT COUNT(*) AS count FROM chats")["count"],
        "messages": database.fetch_one("SELECT COUNT(*) AS count FROM messages")["count"],
        "memories": database.fetch_one("SELECT COUNT(*) AS count FROM memories")["count"],
    }


@app.get("/api/health")
def health():
    return {"status": "ok", "app": "LORE Chat", "database": str(database.get_database_path())}


@app.get("/api/ollama/status")
async def ollama_status():
    result = await discover_all_models()
    result["models"] = result["models"]
    return result


@app.get("/api/local-ai/status")
async def local_ai_status():
    return await discover_all_models()




@app.post("/api/ollama/import")
async def import_ollama_model(payload: dict, admin: dict = Depends(require_admin)):
    source_value = str(payload.get("gguf_path", "")).strip()
    model_tag = str(payload.get("model_tag", "")).strip()
    if not source_value or "\n" in source_value or "\r" in source_value:
        raise HTTPException(status_code=422, detail="Choose a valid local GGUF file path")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{1,48}", model_tag):
        raise HTTPException(status_code=422, detail="Model tag must use 2–49 letters, numbers, dots, underscores or hyphens")
    source = Path(source_value).expanduser()
    if not source.is_file() or source.suffix.lower() not in {".gguf", ".ggml"}:
        raise HTTPException(status_code=400, detail="The selected model file does not exist or is not a GGUF/GGML file")

    executable = shutil.which("ollama")
    if not executable and os.name == "nt":
        candidates = [
            Path(os.getenv("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe",
            Path("C:/Program Files/Ollama/ollama.exe"),
        ]
        executable = next((str(path) for path in candidates if path.is_file()), None)
    if not executable:
        raise HTTPException(status_code=503, detail="Ollama CLI was not found. Install or start Ollama first.")

    import_dir = None
    try:
        import_dir = Path(tempfile.mkdtemp(prefix=".lore_ollama_import_", dir=str(source.parent)))
        linked_model = import_dir / "model.gguf"
        try:
            os.link(source, linked_model)
        except OSError as error:
            raise HTTPException(
                status_code=400,
                detail="Could not create a temporary hard link beside the selected model. Keep the GGUF on a local NTFS drive and try again.",
            ) from error
        (import_dir / "Modelfile").write_text("FROM ./model.gguf\n", encoding="utf-8")

        def run_import():
            return subprocess.run(
                [executable, "create", model_tag, "-f", "Modelfile"],
                cwd=str(import_dir),
                capture_output=True,
                text=True,
                timeout=3600,
                check=False,
            )

        try:
            result = await asyncio.to_thread(run_import)
        except subprocess.TimeoutExpired as error:
            raise HTTPException(status_code=504, detail="Ollama model import exceeded the one-hour safety limit") from error
        output = ((result.stdout or "") + "\n" + (result.stderr or "")).strip()
        if result.returncode != 0:
            raise HTTPException(status_code=500, detail=output[-6000:] or "Ollama could not import the selected model")
        return {"success": True, "model": model_tag, "output": output[-6000:]}
    finally:
        if import_dir and import_dir.exists():
            shutil.rmtree(import_dir, ignore_errors=True)


@app.get("/api/plots")
def get_plots():
    return database.fetch_all("SELECT * FROM plots ORDER BY updated_at DESC")


@app.post("/api/plots", status_code=201)
def create_plot(payload: PlotCreate):
    item_id = str(uuid.uuid4())
    database.execute(
        "INSERT INTO plots(id, title, description, prompt) VALUES (?, ?, ?, ?)",
        (item_id, payload.title, payload.description, payload.prompt),
    )
    return database.fetch_one("SELECT * FROM plots WHERE id=?", (item_id,))


@app.get("/api/plots/{plot_id}")
def get_plot(plot_id: str):
    plot = database.fetch_one("SELECT * FROM plots WHERE id=?", (plot_id,))
    if not plot:
        raise HTTPException(status_code=404, detail="Plot not found")
    return plot


@app.put("/api/plots/{plot_id}")
def update_plot(plot_id: str, payload: PlotCreate):
    if not database.fetch_one("SELECT id FROM plots WHERE id=?", (plot_id,)):
        raise HTTPException(status_code=404, detail="Plot not found")
    database.execute(
        "UPDATE plots SET title=?, description=?, prompt=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
        (payload.title, payload.description, payload.prompt, plot_id),
    )
    return get_plot(plot_id)


@app.delete("/api/plots/{plot_id}", status_code=204)
def delete_plot(plot_id: str):
    if not database.execute("DELETE FROM plots WHERE id=?", (plot_id,)):
        raise HTTPException(status_code=404, detail="Plot not found")
    return None


@app.get("/api/plots/{plot_id}/characters")
def get_characters(plot_id: str):
    return database.fetch_all("SELECT * FROM characters WHERE plot_id=? ORDER BY position, name", (plot_id,))


@app.post("/api/plots/{plot_id}/characters", status_code=201)
def create_character(plot_id: str, payload: CharacterCreate):
    if not database.fetch_one("SELECT id FROM plots WHERE id=?", (plot_id,)):
        raise HTTPException(status_code=404, detail="Plot not found")
    count = database.fetch_one("SELECT COUNT(*) AS count FROM characters WHERE plot_id=?", (plot_id,))["count"]
    if count >= 10:
        raise HTTPException(status_code=409, detail="A Plot supports up to 10 Character Profiles")
    item_id = str(uuid.uuid4())
    database.execute(
        """INSERT INTO characters(id, plot_id, name, description, appearance, personality, instructions)
        VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (item_id, plot_id, payload.name, payload.description, payload.appearance, payload.personality, payload.instructions),
    )
    return database.fetch_one("SELECT * FROM characters WHERE id=?", (item_id,))


@app.get("/api/plots/{plot_id}/chat-profiles")
def get_chat_profiles(plot_id: str):
    return database.fetch_all("SELECT * FROM chat_profiles WHERE plot_id=? ORDER BY created_at", (plot_id,))


@app.post("/api/plots/{plot_id}/chat-profiles", status_code=201)
def create_chat_profile(plot_id: str, payload: ChatProfileCreate):
    if not database.fetch_one("SELECT id FROM plots WHERE id=?", (plot_id,)):
        raise HTTPException(status_code=404, detail="Plot not found")
    count = database.fetch_one("SELECT COUNT(*) AS count FROM chat_profiles WHERE plot_id=?", (plot_id,))["count"]
    if count >= 5:
        raise HTTPException(status_code=409, detail="A Plot supports up to 5 Chat Profiles")
    item_id = str(uuid.uuid4())
    database.execute(
        """INSERT INTO chat_profiles(id, plot_id, name, description, appearance, personality, role, instructions)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (item_id, plot_id, payload.name, payload.description, payload.appearance, payload.personality, payload.role, payload.instructions),
    )
    return database.fetch_one("SELECT * FROM chat_profiles WHERE id=?", (item_id,))


@app.get("/api/plots/{plot_id}/episodes")
def get_episodes(plot_id: str):
    return database.fetch_all("SELECT * FROM episodes WHERE plot_id=? ORDER BY position", (plot_id,))


@app.post("/api/plots/{plot_id}/episodes", status_code=201)
def create_episode(plot_id: str, payload: EpisodeCreate):
    if not database.fetch_one("SELECT id FROM plots WHERE id=?", (plot_id,)):
        raise HTTPException(status_code=404, detail="Plot not found")
    count = database.fetch_one("SELECT COUNT(*) AS count FROM episodes WHERE plot_id=?", (plot_id,))["count"]
    if count >= 5:
        raise HTTPException(status_code=409, detail="A Plot supports up to 5 Episodes")
    item_id = str(uuid.uuid4())
    with database.connect() as connection:
        if payload.is_default:
            connection.execute("UPDATE episodes SET is_default=0 WHERE plot_id=?", (plot_id,))
        connection.execute(
            """INSERT INTO episodes(id, plot_id, title, description, opening_scene, is_default, position)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (item_id, plot_id, payload.title, payload.description, payload.opening_scene, int(payload.is_default), count),
        )
        connection.commit()
    return database.fetch_one("SELECT * FROM episodes WHERE id=?", (item_id,))


@app.get("/api/plots/{plot_id}/sourcebooks")
def get_sourcebooks(plot_id: str):
    return database.fetch_all("SELECT * FROM sourcebooks WHERE plot_id IS NULL OR plot_id=? ORDER BY title", (plot_id,))


@app.post("/api/plots/{plot_id}/sourcebooks", status_code=201)
def create_sourcebook(plot_id: str, payload: SourcebookCreate):
    if not database.fetch_one("SELECT id FROM plots WHERE id=?", (plot_id,)):
        raise HTTPException(status_code=404, detail="Plot not found")
    item_id = str(uuid.uuid4())
    database.execute(
        "INSERT INTO sourcebooks(id, plot_id, title, description) VALUES (?, ?, ?, ?)",
        (item_id, plot_id, payload.title, payload.description),
    )
    return database.fetch_one("SELECT * FROM sourcebooks WHERE id=?", (item_id,))


@app.post("/api/sourcebooks/{sourcebook_id}/entries", status_code=201)
def create_sourcebook_entry(sourcebook_id: str, payload: SourcebookEntryCreate):
    sourcebook = database.fetch_one("SELECT * FROM sourcebooks WHERE id=?", (sourcebook_id,))
    if not sourcebook:
        raise HTTPException(status_code=404, detail="Sourcebook not found")
    item_id = str(uuid.uuid4())
    database.execute(
        """INSERT INTO sourcebook_entries
        (id, sourcebook_id, plot_id, title, keywords, content, category, priority, enabled,
         always_active, case_sensitive, whole_word)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (item_id, sourcebook_id, sourcebook["plot_id"], payload.title, json.dumps(payload.keywords),
         payload.content, payload.category, payload.priority, int(payload.enabled), int(payload.always_active),
         int(payload.case_sensitive), int(payload.whole_word)),
    )
    return database.fetch_one("SELECT * FROM sourcebook_entries WHERE id=?", (item_id,))


@app.post("/api/chats", status_code=201)
def create_chat(payload: ChatCreate, plot_id: str):
    if not database.fetch_one("SELECT id FROM plots WHERE id=?", (plot_id,)):
        raise HTTPException(status_code=404, detail="Plot not found")
    if payload.episode_id and not database.fetch_one(
        "SELECT id FROM episodes WHERE id=? AND plot_id=?", (payload.episode_id, plot_id)
    ):
        raise HTTPException(status_code=400, detail="Episode does not belong to this Plot")
    if payload.chat_profile_id and not database.fetch_one(
        "SELECT id FROM chat_profiles WHERE id=? AND plot_id=?", (payload.chat_profile_id, plot_id)
    ):
        raise HTTPException(status_code=400, detail="Chat Profile does not belong to this Plot")
    chat_id = str(uuid.uuid4())
    database.execute(
        "INSERT INTO chats(id, plot_id, episode_id, chat_profile_id, title, model) VALUES (?, ?, ?, ?, ?, ?)",
        (chat_id, plot_id, payload.episode_id, payload.chat_profile_id, payload.title, payload.model),
    )
    return database.fetch_one("SELECT * FROM chats WHERE id=?", (chat_id,))


@app.get("/api/chats")
def get_chats(include_archived: bool = False):
    archive_filter = "" if include_archived else "WHERE COALESCE(chat_metadata.archived, 0)=0"
    query = """SELECT chats.*, plots.title AS plot_title,
        COALESCE(chat_metadata.archived, 0) AS archived
        FROM chats JOIN plots ON plots.id=chats.plot_id
        LEFT JOIN chat_metadata ON chat_metadata.chat_id=chats.id
        """ + archive_filter + " ORDER BY chats.updated_at DESC"
    return database.fetch_all(query)


@app.get("/api/chats/{chat_id}/messages")
def get_messages(chat_id: str):
    if not database.fetch_one("SELECT id FROM chats WHERE id=?", (chat_id,)):
        raise HTTPException(status_code=404, detail="Chat not found")
    return database.fetch_all(
        """SELECT messages.*, EXISTS(SELECT 1 FROM message_bookmarks
        WHERE message_bookmarks.message_id=messages.id) AS bookmarked
        FROM messages WHERE chat_id=? ORDER BY created_at, rowid""",
        (chat_id,),
    )


@app.post("/api/chats/{chat_id}/messages/stream")
async def send_message(chat_id: str, payload: UserMessageCreate):
    return await build_chat_stream(chat_id, payload, append_user=True)


@app.post("/api/chats/{chat_id}/regenerate")
async def regenerate_chat(chat_id: str, payload: dict = Body(default={})):
    chat = database.fetch_one("SELECT * FROM chats WHERE id=?", (chat_id,))
    if not chat:
        raise HTTPException(status_code=404, detail="Chat not found")
    last_user = database.fetch_one(
        """SELECT id, content FROM messages WHERE chat_id=? AND role='user'
        ORDER BY rowid DESC LIMIT 1""",
        (chat_id,),
    )
    if not last_user:
        raise HTTPException(status_code=400, detail="There is no user message to regenerate")
    database.execute(
        """DELETE FROM messages WHERE chat_id=?
        AND rowid > (SELECT rowid FROM messages WHERE id=?)""",
        (chat_id, last_user["id"]),
    )
    model = str(payload.get("model") or chat["model"] or "")
    message = UserMessageCreate(content=last_user["content"], model=model)
    return await build_chat_stream(chat_id, message, append_user=False)


async def build_chat_stream(chat_id: str, payload: UserMessageCreate, append_user: bool = True):
    chat = database.fetch_one("SELECT * FROM chats WHERE id=?", (chat_id,))
    if not chat:
        raise HTTPException(status_code=404, detail="Chat not found")
    config_row = database.fetch_one("SELECT value FROM app_settings WHERE key='primary_model'")
    model = payload.model or chat["model"] or (config_row["value"] if config_row else "")
    if not model:
        raise HTTPException(status_code=400, detail="Choose an installed Ollama model before sending a message")

    plot = database.fetch_one("SELECT * FROM plots WHERE id=?", (chat["plot_id"],))
    characters = database.fetch_all(
        "SELECT * FROM characters WHERE plot_id=? ORDER BY position",
        (chat["plot_id"],),
    )
    for character in characters:
        detail_row = database.fetch_one(
            "SELECT details_json FROM character_details WHERE character_id=?",
            (character["id"],),
        )
        character["details"] = json.loads(detail_row["details_json"]) if detail_row else {}
        character["mannerisms"] = database.fetch_all(
            "SELECT category, content FROM character_mannerisms WHERE character_id=? ORDER BY created_at",
            (character["id"],),
        )

    player = database.fetch_one(
        "SELECT * FROM chat_profiles WHERE id=?",
        (chat["chat_profile_id"],),
    ) if chat["chat_profile_id"] else None
    episode = database.fetch_one(
        "SELECT * FROM episodes WHERE id=?",
        (chat["episode_id"],),
    ) if chat["episode_id"] else None

    if append_user:
        database.execute(
            "INSERT INTO messages(id, chat_id, role, content) VALUES (?, ?, 'user', ?)",
            (str(uuid.uuid4()), chat_id, payload.content),
        )
    history = database.fetch_all(
        "SELECT role, content FROM messages WHERE chat_id=? ORDER BY created_at DESC, rowid DESC LIMIT 20",
        (chat_id,),
    )
    history.reverse()
    recent_context = "\n".join(item["content"] for item in history[-8:])

    entries = database.fetch_all(
        """SELECT DISTINCT sourcebook_entries.* FROM sourcebook_entries
        LEFT JOIN sourcebooks ON sourcebooks.id=sourcebook_entries.sourcebook_id
        LEFT JOIN plot_sourcebooks ON plot_sourcebooks.sourcebook_id=sourcebooks.id
        WHERE sourcebook_entries.enabled=1 AND
        (sourcebook_entries.plot_id=? OR sourcebooks.plot_id IS NULL
         OR sourcebooks.plot_id=? OR plot_sourcebooks.plot_id=?)""",
        (chat["plot_id"], chat["plot_id"], chat["plot_id"]),
    )
    activated = retrieve_entries(entries, recent_context, limit=8)

    style_row = database.fetch_one(
        "SELECT data_json FROM plot_sections WHERE plot_id=? AND section='style'",
        (chat["plot_id"],),
    )
    plugins_row = database.fetch_one(
        "SELECT data_json FROM plot_sections WHERE plot_id=? AND section='plugins'",
        (chat["plot_id"],),
    )
    setup_row = database.fetch_one(
        "SELECT data_json FROM plot_sections WHERE plot_id=? AND section='setup'",
        (chat["plot_id"],),
    )
    style = json.loads(style_row["data_json"]) if style_row else {}
    plugins = json.loads(plugins_row["data_json"]) if plugins_row else {}
    setup = json.loads(setup_row["data_json"]) if setup_row else {}

    memory_rows = database.fetch_all(
        """SELECT * FROM memories WHERE plot_id=?
        AND (chat_id=? OR chat_id IS NULL)
        AND (chat_profile_id=? OR chat_profile_id IS NULL)
        ORDER BY pinned DESC, priority DESC, created_at DESC""",
        (chat["plot_id"], chat_id, chat["chat_profile_id"]),
    )
    memories = retrieve_relevant_memories(memory_rows, recent_context, limit=8)
    summary_row = database.fetch_one(
        "SELECT content FROM conversation_summaries WHERE chat_id=?",
        (chat_id,),
    )
    scene_row = database.fetch_one(
        "SELECT state_json FROM scene_states WHERE chat_id=?",
        (chat_id,),
    )
    scene_state = json.loads(scene_row["state_json"]) if scene_row else {}
    relationships = database.fetch_all(
        """SELECT r.*, a.name AS character_a_name, b.name AS character_b_name
        FROM character_relationships r
        JOIN characters a ON a.id=r.character_a_id
        JOIN characters b ON b.id=r.character_b_id
        WHERE r.plot_id=? AND (r.chat_id=? OR r.chat_id IS NULL)""",
        (chat["plot_id"], chat_id),
    )

    system_prompt = build_system_prompt(
        plot, characters, player, episode, activated, style=style, plugins=plugins,
        memories=memories, summary=summary_row["content"] if summary_row else "",
        scene_state=scene_state, relationships=relationships
    )
    model_messages = [{"role": "system", "content": system_prompt}] + [
        {"role": item["role"], "content": item["content"]} for item in history
    ]
    context_row = database.fetch_one("SELECT value FROM app_settings WHERE key='default_context_length'")
    default_context = int(context_row["value"]) if context_row else 4096
    context_length = int(setup.get("context_length", default_context))
    if context_length not in (4096, 8192):
        context_length = 4096

    async def event_stream():
        try:
            draft_tokens = []
            async for token in stream_chat(model, model_messages, {"num_ctx": context_length}):
                draft_tokens.append(token)
                yield "data: " + json.dumps({"token": token}, ensure_ascii=False) + "\n\n"

            answer = "".join(draft_tokens).strip()
            recent_assistant = [
                item["content"] for item in history if item["role"] == "assistant"
            ]
            if answer and is_repetitive(answer, recent_assistant):
                yield "data: " + json.dumps({"reset": True}, ensure_ascii=False) + "\n\n"
                retry_messages = model_messages + [
                    {"role": "system", "content": (
                        "ANTI-REPETITION RETRY: Your previous draft was too similar to recent story replies. "
                        "Write a genuinely new continuation. Do not repeat its question, dialogue, body language, "
                        "scene opening, closing hook, or narrative beats. Preserve all facts and user agency. "
                        "Advance only as far as the user's turn allows."
                    )},
                    {"role": "assistant", "content": answer},
                    {"role": "user", "content": "Rewrite the continuation with fresh wording and a new natural reaction."}
                ]
                retry_tokens = []
                async for token in stream_chat(model, retry_messages, {"num_ctx": context_length}):
                    retry_tokens.append(token)
                    yield "data: " + json.dumps({"token": token}, ensure_ascii=False) + "\n\n"
                retry_answer = "".join(retry_tokens).strip()
                if retry_answer:
                    answer = retry_answer

            if answer:
                database.execute(
                    "INSERT INTO messages(id, chat_id, role, content) VALUES (?, ?, 'assistant', ?)",
                    (str(uuid.uuid4()), chat_id, answer),
                )
                database.execute(
                    "UPDATE chats SET model=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
                    (model, chat_id),
                )
            yield "data: " + json.dumps(
                {
                    "done": True,
                    "activated_sourcebook_entries": [item["title"] for item in activated],
                },
                ensure_ascii=False,
            ) + "\n\n"
        except (httpx.HTTPError, ValueError, RuntimeError) as error:
            yield "data: " + json.dumps({"reset": True}, ensure_ascii=False) + "\n\n"
            yield "data: " + json.dumps({"error": str(error)}, ensure_ascii=False) + "\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@app.get("/")
def serve_home():
    return FileResponse(WEB_DIR / "index.html")


MEDIA_DIR = database.get_data_dir() / "media"
MEDIA_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/assets", StaticFiles(directory=WEB_DIR / "assets", check_dir=False), name="assets")
app.mount("/local-media", StaticFiles(directory=MEDIA_DIR, check_dir=False), name="local-media")
