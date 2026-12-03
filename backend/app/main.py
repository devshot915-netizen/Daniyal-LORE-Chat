from __future__ import annotations

import json
import uuid
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import database
from .creator_api import router as creator_router, initialize_creator_schema
from .schemas import ChatCreate, ChatProfileCreate, CharacterCreate, EpisodeCreate, PlotCreate, SourcebookCreate, SourcebookEntryCreate, UserMessageCreate
from .services.ollama_service import list_models, stream_chat
from .services.prompt_builder import build_system_prompt
from .services.sourcebook import retrieve_entries

app = FastAPI(title="LORE Chat Local API", version="0.2.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:8000", "http://localhost:8000"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type"],
)
app.include_router(creator_router)

ROOT_DIR = Path(__file__).resolve().parents[2]
WEB_DIR = ROOT_DIR / "web"


@app.on_event("startup")
def on_startup() -> None:
    database.initialize_database()
    initialize_creator_schema()


@app.get("/api/health")
def health():
    return {"status": "ok", "app": "LORE Chat", "database": str(database.get_database_path())}


@app.get("/api/ollama/status")
async def ollama_status():
    try:
        models = await list_models()
        return {"connected": True, "models": models}
    except (httpx.HTTPError, ValueError) as error:
        return {"connected": False, "models": [], "error": str(error)}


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
def get_chats():
    return database.fetch_all(
        """SELECT chats.*, plots.title AS plot_title FROM chats
        JOIN plots ON plots.id=chats.plot_id ORDER BY chats.updated_at DESC"""
    )


@app.get("/api/chats/{chat_id}/messages")
def get_messages(chat_id: str):
    if not database.fetch_one("SELECT id FROM chats WHERE id=?", (chat_id,)):
        raise HTTPException(status_code=404, detail="Chat not found")
    return database.fetch_all("SELECT * FROM messages WHERE chat_id=? ORDER BY created_at, rowid", (chat_id,))


@app.post("/api/chats/{chat_id}/messages/stream")
async def send_message(chat_id: str, payload: UserMessageCreate):
    chat = database.fetch_one("SELECT * FROM chats WHERE id=?", (chat_id,))
    if not chat:
        raise HTTPException(status_code=404, detail="Chat not found")
    model = payload.model or chat["model"]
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

    system_prompt = build_system_prompt(
        plot, characters, player, episode, activated, style=style, plugins=plugins
    )
    model_messages = [{"role": "system", "content": system_prompt}] + [
        {"role": item["role"], "content": item["content"]} for item in history
    ]
    context_length = int(setup.get("context_length", 4096))
    if context_length not in (4096, 8192):
        context_length = 4096

    async def event_stream():
        full_response = []
        try:
            async for token in stream_chat(model, model_messages, {"num_ctx": context_length}):
                full_response.append(token)
                yield "data: " + json.dumps({"token": token}, ensure_ascii=False) + "\n\n"
            answer = "".join(full_response).strip()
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
            yield "data: " + json.dumps({"error": str(error)}, ensure_ascii=False) + "\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@app.get("/")
def serve_home():
    return FileResponse(WEB_DIR / "index.html")


app.mount("/assets", StaticFiles(directory=WEB_DIR / "assets", check_dir=False), name="assets")
