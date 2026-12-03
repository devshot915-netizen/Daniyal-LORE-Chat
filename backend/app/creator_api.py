from __future__ import annotations

import json
import uuid

from fastapi import APIRouter, Body, File, HTTPException, UploadFile

from . import database

router = APIRouter(prefix="/api", tags=["creator"])
ALLOWED_SECTIONS = {"style", "plugins", "about", "setup", "prompt"}


def initialize_creator_schema() -> None:
    with database.connect() as connection:
        connection.executescript("""
        CREATE TABLE IF NOT EXISTS plot_sections (
            plot_id TEXT NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
            section TEXT NOT NULL,
            data_json TEXT NOT NULL DEFAULT '{}',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(plot_id, section)
        );
        CREATE TABLE IF NOT EXISTS character_mannerisms (
            id TEXT PRIMARY KEY,
            character_id TEXT NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
            category TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS character_images (
            id TEXT PRIMARY KEY,
            character_id TEXT NOT NULL REFERENCES characters(id) ON DELETE CASCADE,
            file_path TEXT NOT NULL,
            position INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS character_details (
            character_id TEXT PRIMARY KEY REFERENCES characters(id) ON DELETE CASCADE,
            details_json TEXT NOT NULL DEFAULT '{}',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS plot_sourcebooks (
            plot_id TEXT NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
            sourcebook_id TEXT NOT NULL REFERENCES sourcebooks(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(plot_id, sourcebook_id)
        );
        CREATE TABLE IF NOT EXISTS media (
            id TEXT PRIMARY KEY,
            plot_id TEXT NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
            owner_type TEXT NOT NULL,
            owner_id TEXT NOT NULL,
            relative_path TEXT NOT NULL UNIQUE,
            original_name TEXT NOT NULL,
            content_type TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS episode_images (
            id TEXT PRIMARY KEY,
            episode_id TEXT NOT NULL REFERENCES episodes(id) ON DELETE CASCADE,
            media_id TEXT NOT NULL REFERENCES media(id) ON DELETE CASCADE,
            position INTEGER NOT NULL DEFAULT 0
        );
        """)
        connection.commit()


def require_plot(plot_id: str) -> dict:
    item = database.fetch_one("SELECT * FROM plots WHERE id=?", (plot_id,))
    if not item:
        raise HTTPException(status_code=404, detail="Plot not found")
    return item


def require_character(character_id: str) -> dict:
    item = database.fetch_one("SELECT * FROM characters WHERE id=?", (character_id,))
    if not item:
        raise HTTPException(status_code=404, detail="Character not found")
    return item


def require_profile(profile_id: str) -> dict:
    item = database.fetch_one("SELECT * FROM chat_profiles WHERE id=?", (profile_id,))
    if not item:
        raise HTTPException(status_code=404, detail="Chat Profile not found")
    return item




@router.post("/plots/{plot_id}/media/{owner_type}/{owner_id}", status_code=201)
async def upload_plot_media(plot_id: str, owner_type: str, owner_id: str, file: UploadFile = File(...)):
    from pathlib import Path
    from . import database
    import uuid

    require_plot(plot_id)
    if owner_type == "plot":
        if owner_id != plot_id:
            raise HTTPException(status_code=400, detail="Plot media owner does not match the Plot")
    elif owner_type == "character":
        character = require_character(owner_id)
        if character["plot_id"] != plot_id:
            raise HTTPException(status_code=400, detail="Character does not belong to this Plot")
        image_count = database.fetch_one(
            "SELECT COUNT(*) AS count FROM character_images WHERE character_id=?",
            (owner_id,),
        )["count"]
        if image_count >= 5:
            raise HTTPException(status_code=409, detail="A character supports up to five images")
    elif owner_type == "episode":
        episode = database.fetch_one("SELECT * FROM episodes WHERE id=?", (owner_id,))
        if not episode or episode["plot_id"] != plot_id:
            raise HTTPException(status_code=400, detail="Episode does not belong to this Plot")
    else:
        raise HTTPException(status_code=422, detail="Unsupported media owner type")

    filename = Path(file.filename or "image").name
    extension = Path(filename).suffix.lower()
    allowed = {
        ".png": ("image/png", b"\x89PNG\r\n\x1a\n"),
        ".jpg": ("image/jpeg", b"\xff\xd8\xff"),
        ".jpeg": ("image/jpeg", b"\xff\xd8\xff"),
        ".webp": ("image/webp", b"RIFF"),
        ".gif": ("image/gif", b"GIF8"),
    }
    if extension not in allowed:
        raise HTTPException(status_code=415, detail="Use PNG, JPG, WEBP or GIF images")
    expected_type, signature = allowed[extension]
    data = await file.read(15 * 1024 * 1024 + 1)
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Image exceeds the 15 MB limit")
    if len(data) < 8 or not data.startswith(signature):
        raise HTTPException(status_code=415, detail="The uploaded file does not match a supported image format")
    if extension == ".webp" and data[8:12] != b"WEBP":
        raise HTTPException(status_code=415, detail="Invalid WEBP image signature")

    media_id = str(uuid.uuid4())
    relative_path = Path("plots") / plot_id / owner_type / (media_id + extension)
    media_root = database.get_data_dir() / "media"
    destination = media_root / relative_path
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(data)
    content_type = expected_type
    database.execute(
        """INSERT INTO media(id, plot_id, owner_type, owner_id, relative_path, original_name, content_type)
        VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (media_id, plot_id, owner_type, owner_id, relative_path.as_posix(), filename, content_type),
    )
    if owner_type == "character":
        database.execute(
            "INSERT INTO character_images(id, character_id, file_path, position) VALUES (?, ?, ?, ?)",
            (media_id, owner_id, relative_path.as_posix(), image_count),
        )
    if owner_type == "episode":
        position = database.fetch_one(
            "SELECT COUNT(*) AS count FROM episode_images WHERE episode_id=?", (owner_id,)
        )["count"]
        database.execute(
            "INSERT INTO episode_images(id, episode_id, media_id, position) VALUES (?, ?, ?, ?)",
            (str(uuid.uuid4()), owner_id, media_id, position),
        )
    return {
        "id": media_id,
        "url": "/local-media/" + relative_path.as_posix(),
        "relative_path": relative_path.as_posix(),
        "original_name": filename,
        "content_type": content_type,
    }


@router.get("/plots/{plot_id}/media")
def list_plot_media(plot_id: str):
    require_plot(plot_id)
    items = database.fetch_all("SELECT * FROM media WHERE plot_id=? ORDER BY created_at DESC", (plot_id,))
    for item in items:
        item["url"] = "/local-media/" + item["relative_path"]
    return items

@router.get("/plots/{plot_id}/sections/{section}")
def get_plot_section(plot_id: str, section: str):
    require_plot(plot_id)
    if section not in ALLOWED_SECTIONS:
        raise HTTPException(status_code=404, detail="Unknown Creator section")
    row = database.fetch_one(
        "SELECT data_json, updated_at FROM plot_sections WHERE plot_id=? AND section=?",
        (plot_id, section),
    )
    return {
        "plot_id": plot_id,
        "section": section,
        "data": json.loads(row["data_json"]) if row else {},
        "updated_at": row["updated_at"] if row else None,
    }


@router.put("/plots/{plot_id}/sections/{section}")
def save_plot_section(plot_id: str, section: str, payload: dict = Body(...)):
    require_plot(plot_id)
    if section not in ALLOWED_SECTIONS:
        raise HTTPException(status_code=404, detail="Unknown Creator section")
    encoded = json.dumps(payload, ensure_ascii=False)
    if len(encoded) > 50000:
        raise HTTPException(status_code=413, detail="Creator section is too large")
    with database.connect() as connection:
        connection.execute(
            """INSERT INTO plot_sections(plot_id, section, data_json, updated_at)
            VALUES (?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(plot_id, section) DO UPDATE SET
            data_json=excluded.data_json, updated_at=CURRENT_TIMESTAMP""",
            (plot_id, section, encoded),
        )
        connection.commit()
    return get_plot_section(plot_id, section)


@router.put("/characters/{character_id}")
def update_character(character_id: str, payload: dict = Body(...)):
    character = require_character(character_id)
    name = str(payload.get("name", character["name"])).strip()
    if not name or len(name) > 25:
        raise HTTPException(status_code=422, detail="Character name must contain 1–25 characters")
    values = {
        key: str(payload.get(key, character[key]))
        for key in ("description", "appearance", "personality", "instructions")
    }
    database.execute(
        """UPDATE characters SET name=?, description=?, appearance=?, personality=?, instructions=?
        WHERE id=?""",
        (name, values["description"], values["appearance"], values["personality"], values["instructions"], character_id),
    )
    return database.fetch_one("SELECT * FROM characters WHERE id=?", (character_id,))


@router.delete("/characters/{character_id}", status_code=204)
def delete_character(character_id: str):
    require_character(character_id)
    media_items = database.fetch_all("SELECT relative_path FROM media WHERE owner_type='character' AND owner_id=?", (character_id,))
    for item in media_items:
        (database.get_data_dir() / "media" / item["relative_path"]).unlink(missing_ok=True)
    database.execute("DELETE FROM media WHERE owner_type='character' AND owner_id=?", (character_id,))
    database.execute("DELETE FROM characters WHERE id=?", (character_id,))
    return None


@router.get("/characters/{character_id}/details")
def get_character_details(character_id: str):
    require_character(character_id)
    row = database.fetch_one("SELECT details_json FROM character_details WHERE character_id=?", (character_id,))
    return {"character_id": character_id, "details": json.loads(row["details_json"]) if row else {}}


@router.put("/characters/{character_id}/details")
def save_character_details(character_id: str, payload: dict = Body(...)):
    require_character(character_id)
    encoded = json.dumps(payload, ensure_ascii=False)
    if len(encoded) > 25000:
        raise HTTPException(status_code=413, detail="Character details are too large")
    with database.connect() as connection:
        connection.execute(
            """INSERT INTO character_details(character_id, details_json, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(character_id) DO UPDATE SET
            details_json=excluded.details_json, updated_at=CURRENT_TIMESTAMP""",
            (character_id, encoded),
        )
        connection.commit()
    return get_character_details(character_id)


@router.get("/characters/{character_id}/mannerisms")
def get_mannerisms(character_id: str):
    require_character(character_id)
    return database.fetch_all(
        "SELECT * FROM character_mannerisms WHERE character_id=? ORDER BY created_at",
        (character_id,),
    )


@router.post("/characters/{character_id}/mannerisms", status_code=201)
def create_mannerism(character_id: str, payload: dict = Body(...)):
    require_character(character_id)
    category = str(payload.get("category", "Ordinary conversation")).strip()
    content = str(payload.get("content", "")).strip()
    if not content:
        raise HTTPException(status_code=422, detail="Mannerism example cannot be empty")
    total = database.fetch_one(
        "SELECT COALESCE(SUM(LENGTH(content)), 0) AS size FROM character_mannerisms WHERE character_id=?",
        (character_id,),
    )["size"]
    if total + len(content) > 4500:
        raise HTTPException(status_code=413, detail="Mannerism examples exceed the 4,500 character limit")
    item_id = str(uuid.uuid4())
    database.execute(
        "INSERT INTO character_mannerisms(id, character_id, category, content) VALUES (?, ?, ?, ?)",
        (item_id, character_id, category, content),
    )
    return database.fetch_one("SELECT * FROM character_mannerisms WHERE id=?", (item_id,))


@router.delete("/characters/{character_id}/mannerisms/{mannerism_id}", status_code=204)
def delete_mannerism(character_id: str, mannerism_id: str):
    require_character(character_id)
    if not database.execute(
        "DELETE FROM character_mannerisms WHERE id=? AND character_id=?",
        (mannerism_id, character_id),
    ):
        raise HTTPException(status_code=404, detail="Mannerism example not found")
    return None


@router.get("/characters/{character_id}/images")
def get_character_images(character_id: str):
    require_character(character_id)
    return database.fetch_all(
        "SELECT * FROM character_images WHERE character_id=? ORDER BY position",
        (character_id,),
    )


@router.post("/characters/{character_id}/images", status_code=201)
def register_character_image(character_id: str, payload: dict = Body(...)):
    require_character(character_id)
    path = str(payload.get("file_path", "")).strip()
    if not path:
        raise HTTPException(status_code=422, detail="Image file path is required")
    count = database.fetch_one(
        "SELECT COUNT(*) AS count FROM character_images WHERE character_id=?",
        (character_id,),
    )["count"]
    if count >= 5:
        raise HTTPException(status_code=409, detail="A character supports up to five images")
    item_id = str(uuid.uuid4())
    database.execute(
        "INSERT INTO character_images(id, character_id, file_path, position) VALUES (?, ?, ?, ?)",
        (item_id, character_id, path, count),
    )
    return database.fetch_one("SELECT * FROM character_images WHERE id=?", (item_id,))


@router.delete("/characters/{character_id}/images/{image_id}", status_code=204)
def delete_character_image(character_id: str, image_id: str):
    require_character(character_id)
    image = database.fetch_one(
        "SELECT * FROM character_images WHERE id=? AND character_id=?",
        (image_id, character_id),
    )
    if not image:
        raise HTTPException(status_code=404, detail="Character image not found")
    (database.get_data_dir() / "media" / image["file_path"]).unlink(missing_ok=True)
    database.execute("DELETE FROM media WHERE id=?", (image_id,))
    database.execute("DELETE FROM character_images WHERE id=? AND character_id=?", (image_id, character_id))
    return None




@router.get("/episodes/{episode_id}/images")
def get_episode_images(episode_id: str):
    episode = database.fetch_one("SELECT id FROM episodes WHERE id=?", (episode_id,))
    if not episode:
        raise HTTPException(status_code=404, detail="Episode not found")
    items = database.fetch_all(
        """SELECT media.*, episode_images.position FROM episode_images
        JOIN media ON media.id=episode_images.media_id
        WHERE episode_images.episode_id=? ORDER BY episode_images.position""",
        (episode_id,),
    )
    for item in items:
        item["url"] = "/local-media/" + item["relative_path"]
    return items


@router.delete("/episodes/{episode_id}/images/{media_id}", status_code=204)
def delete_episode_image(episode_id: str, media_id: str):
    episode = database.fetch_one("SELECT id FROM episodes WHERE id=?", (episode_id,))
    if not episode:
        raise HTTPException(status_code=404, detail="Episode not found")
    media = database.fetch_one(
        """SELECT media.* FROM media JOIN episode_images ON episode_images.media_id=media.id
        WHERE episode_images.episode_id=? AND media.id=?""",
        (episode_id, media_id),
    )
    if not media:
        raise HTTPException(status_code=404, detail="Episode image not found")
    (database.get_data_dir() / "media" / media["relative_path"]).unlink(missing_ok=True)
    database.execute("DELETE FROM media WHERE id=?", (media_id,))
    return None

@router.put("/chat-profiles/{profile_id}")
def update_chat_profile(profile_id: str, payload: dict = Body(...)):
    profile = require_profile(profile_id)
    name = str(payload.get("name", profile["name"])).strip()
    if not name:
        raise HTTPException(status_code=422, detail="Chat Profile name is required")
    values = {
        key: str(payload.get(key, profile[key]))
        for key in ("description", "appearance", "personality", "role", "instructions")
    }
    database.execute(
        """UPDATE chat_profiles SET name=?, description=?, appearance=?, personality=?, role=?, instructions=?
        WHERE id=?""",
        (name, values["description"], values["appearance"], values["personality"], values["role"], values["instructions"], profile_id),
    )
    return database.fetch_one("SELECT * FROM chat_profiles WHERE id=?", (profile_id,))


@router.delete("/chat-profiles/{profile_id}", status_code=204)
def delete_chat_profile(profile_id: str):
    require_profile(profile_id)
    database.execute("DELETE FROM chat_profiles WHERE id=?", (profile_id,))
    return None


@router.put("/episodes/{episode_id}")
def update_episode(episode_id: str, payload: dict = Body(...)):
    episode = database.fetch_one("SELECT * FROM episodes WHERE id=?", (episode_id,))
    if not episode:
        raise HTTPException(status_code=404, detail="Episode not found")
    title = str(payload.get("title", episode["title"])).strip()
    scene = str(payload.get("opening_scene", episode["opening_scene"]))
    if not title:
        raise HTTPException(status_code=422, detail="Episode title is required")
    if len(scene) > 3300:
        raise HTTPException(status_code=422, detail="Opening scene exceeds 3,300 characters")
    is_default = bool(payload.get("is_default", episode["is_default"]))
    with database.connect() as connection:
        if is_default:
            connection.execute("UPDATE episodes SET is_default=0 WHERE plot_id=?", (episode["plot_id"],))
        connection.execute(
            "UPDATE episodes SET title=?, description=?, opening_scene=?, is_default=? WHERE id=?",
            (title, str(payload.get("description", episode["description"])), scene, int(is_default), episode_id),
        )
        connection.commit()
    return database.fetch_one("SELECT * FROM episodes WHERE id=?", (episode_id,))


@router.delete("/episodes/{episode_id}", status_code=204)
def delete_episode(episode_id: str):
    if not database.execute("DELETE FROM episodes WHERE id=?", (episode_id,)):
        raise HTTPException(status_code=404, detail="Episode not found")
    return None


@router.get("/plots/{plot_id}/sourcebook-entries")
def get_plot_sourcebook_entries(plot_id: str):
    require_plot(plot_id)
    return database.fetch_all(
        """SELECT DISTINCT sourcebook_entries.*, sourcebooks.title AS sourcebook_title
        FROM sourcebook_entries LEFT JOIN sourcebooks ON sourcebooks.id=sourcebook_entries.sourcebook_id
        LEFT JOIN plot_sourcebooks ON plot_sourcebooks.sourcebook_id=sourcebooks.id
        WHERE sourcebook_entries.plot_id=? OR sourcebooks.plot_id IS NULL
        OR sourcebooks.plot_id=? OR plot_sourcebooks.plot_id=?
        ORDER BY sourcebook_entries.priority DESC""",
        (plot_id, plot_id, plot_id),
    )


@router.put("/sourcebook-entries/{entry_id}")
def update_sourcebook_entry(entry_id: str, payload: dict = Body(...)):
    entry = database.fetch_one("SELECT * FROM sourcebook_entries WHERE id=?", (entry_id,))
    if not entry:
        raise HTTPException(status_code=404, detail="Sourcebook entry not found")
    keywords = payload.get("keywords", json.loads(entry["keywords"]))
    if not isinstance(keywords, list) or len(keywords) > 5:
        raise HTTPException(status_code=422, detail="A Sourcebook entry supports up to five keywords")
    content = str(payload.get("content", entry["content"]))
    if not content.strip():
        raise HTTPException(status_code=422, detail="Sourcebook content cannot be empty")
    database.execute(
        """UPDATE sourcebook_entries SET title=?, keywords=?, content=?, category=?, priority=?,
        enabled=?, always_active=?, case_sensitive=?, whole_word=? WHERE id=?""",
        (str(payload.get("title", entry["title"])), json.dumps(keywords, ensure_ascii=False), content,
         str(payload.get("category", entry["category"])), int(payload.get("priority", entry["priority"])),
         int(payload.get("enabled", entry["enabled"])), int(payload.get("always_active", entry["always_active"])),
         int(payload.get("case_sensitive", entry["case_sensitive"])), int(payload.get("whole_word", entry["whole_word"])),
         entry_id),
    )
    return database.fetch_one("SELECT * FROM sourcebook_entries WHERE id=?", (entry_id,))


@router.delete("/sourcebook-entries/{entry_id}", status_code=204)
def delete_sourcebook_entry(entry_id: str):
    if not database.execute("DELETE FROM sourcebook_entries WHERE id=?", (entry_id,)):
        raise HTTPException(status_code=404, detail="Sourcebook entry not found")
    return None




@router.put("/sourcebooks/{sourcebook_id}")
def update_sourcebook(sourcebook_id: str, payload: dict = Body(...)):
    sourcebook = database.fetch_one("SELECT * FROM sourcebooks WHERE id=?", (sourcebook_id,))
    if not sourcebook:
        raise HTTPException(status_code=404, detail="Sourcebook not found")
    title = str(payload.get("title", sourcebook["title"])).strip()
    if not title:
        raise HTTPException(status_code=422, detail="Sourcebook title is required")
    database.execute(
        "UPDATE sourcebooks SET title=?, description=? WHERE id=?",
        (title, str(payload.get("description", sourcebook["description"])), sourcebook_id),
    )
    return database.fetch_one("SELECT * FROM sourcebooks WHERE id=?", (sourcebook_id,))


@router.delete("/sourcebooks/{sourcebook_id}", status_code=204)
def delete_sourcebook(sourcebook_id: str):
    if not database.execute("DELETE FROM sourcebooks WHERE id=?", (sourcebook_id,)):
        raise HTTPException(status_code=404, detail="Sourcebook not found")
    return None

@router.post("/plots/{plot_id}/sourcebooks/{sourcebook_id}/attach", status_code=201)
def attach_sourcebook(plot_id: str, sourcebook_id: str):
    require_plot(plot_id)
    if not database.fetch_one("SELECT id FROM sourcebooks WHERE id=?", (sourcebook_id,)):
        raise HTTPException(status_code=404, detail="Sourcebook not found")
    with database.connect() as connection:
        connection.execute(
            "INSERT OR IGNORE INTO plot_sourcebooks(plot_id, sourcebook_id) VALUES (?, ?)",
            (plot_id, sourcebook_id),
        )
        connection.commit()
    return {"plot_id": plot_id, "sourcebook_id": sourcebook_id, "attached": True}


@router.get("/plots/{plot_id}/creator-overview")
def creator_overview(plot_id: str):
    require_plot(plot_id)
    characters = database.fetch_all("SELECT * FROM characters WHERE plot_id=? ORDER BY position", (plot_id,))
    for character in characters:
        row = database.fetch_one("SELECT details_json FROM character_details WHERE character_id=?", (character["id"],))
        character["details"] = json.loads(row["details_json"]) if row else {}
        character["mannerisms"] = database.fetch_all(
            "SELECT * FROM character_mannerisms WHERE character_id=? ORDER BY created_at",
            (character["id"],),
        )
        character["images"] = database.fetch_all(
            "SELECT * FROM character_images WHERE character_id=? ORDER BY position",
            (character["id"],),
        )
        for image in character["images"]:
            image["url"] = "/local-media/" + image["file_path"]
    return {
        "characters": characters,
        "chat_profiles": database.fetch_all("SELECT * FROM chat_profiles WHERE plot_id=? ORDER BY created_at", (plot_id,)),
        "episodes": database.fetch_all("SELECT * FROM episodes WHERE plot_id=? ORDER BY position", (plot_id,)),
        "sourcebooks": database.fetch_all(
            """SELECT DISTINCT sourcebooks.* FROM sourcebooks LEFT JOIN plot_sourcebooks
            ON plot_sourcebooks.sourcebook_id=sourcebooks.id
            WHERE sourcebooks.plot_id=? OR sourcebooks.plot_id IS NULL OR plot_sourcebooks.plot_id=?""",
            (plot_id, plot_id),
        ),
        "sections": {
            row["section"]: json.loads(row["data_json"])
            for row in database.fetch_all("SELECT section, data_json FROM plot_sections WHERE plot_id=?", (plot_id,))
        },
    }
