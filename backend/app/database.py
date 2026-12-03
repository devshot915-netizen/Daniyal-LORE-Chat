from __future__ import annotations

import os
import sqlite3
from pathlib import Path

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS plots (
 id TEXT PRIMARY KEY, title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
 prompt TEXT NOT NULL DEFAULT '', is_draft INTEGER NOT NULL DEFAULT 1,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS characters (
 id TEXT PRIMARY KEY, plot_id TEXT NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
 name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', appearance TEXT NOT NULL DEFAULT '',
 personality TEXT NOT NULL DEFAULT '', instructions TEXT NOT NULL DEFAULT '',
 position INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS chat_profiles (
 id TEXT PRIMARY KEY, plot_id TEXT NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
 name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', appearance TEXT NOT NULL DEFAULT '',
 personality TEXT NOT NULL DEFAULT '', role TEXT NOT NULL DEFAULT '', instructions TEXT NOT NULL DEFAULT '',
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS episodes (
 id TEXT PRIMARY KEY, plot_id TEXT NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
 title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', opening_scene TEXT NOT NULL DEFAULT '',
 is_default INTEGER NOT NULL DEFAULT 0, position INTEGER NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS sourcebooks (
 id TEXT PRIMARY KEY, plot_id TEXT REFERENCES plots(id) ON DELETE CASCADE,
 title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS sourcebook_entries (
 id TEXT PRIMARY KEY, sourcebook_id TEXT REFERENCES sourcebooks(id) ON DELETE CASCADE,
 plot_id TEXT REFERENCES plots(id) ON DELETE CASCADE, title TEXT NOT NULL,
 keywords TEXT NOT NULL DEFAULT '[]', content TEXT NOT NULL, category TEXT NOT NULL DEFAULT 'Custom',
 priority INTEGER NOT NULL DEFAULT 50, enabled INTEGER NOT NULL DEFAULT 1,
 always_active INTEGER NOT NULL DEFAULT 0, case_sensitive INTEGER NOT NULL DEFAULT 0,
 whole_word INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS chats (
 id TEXT PRIMARY KEY, plot_id TEXT NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
 episode_id TEXT REFERENCES episodes(id) ON DELETE SET NULL,
 chat_profile_id TEXT REFERENCES chat_profiles(id) ON DELETE SET NULL,
 title TEXT NOT NULL DEFAULT 'New Story', model TEXT NOT NULL DEFAULT '',
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS messages (
 id TEXT PRIMARY KEY, chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
 role TEXT NOT NULL CHECK(role IN ('system', 'user', 'assistant')), content TEXT NOT NULL,
 parent_message_id TEXT REFERENCES messages(id) ON DELETE SET NULL,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS memories (
 id TEXT PRIMARY KEY, plot_id TEXT NOT NULL REFERENCES plots(id) ON DELETE CASCADE,
 chat_id TEXT REFERENCES chats(id) ON DELETE CASCADE, character_id TEXT REFERENCES characters(id) ON DELETE SET NULL,
 memory_type TEXT NOT NULL, content TEXT NOT NULL,
 source_message_id TEXT REFERENCES messages(id) ON DELETE SET NULL,
 priority INTEGER NOT NULL DEFAULT 50, confidence REAL NOT NULL DEFAULT 0.5,
 pinned INTEGER NOT NULL DEFAULT 0, verified INTEGER NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_characters_plot ON characters(plot_id);
CREATE INDEX IF NOT EXISTS idx_chat_profiles_plot ON chat_profiles(plot_id);
CREATE INDEX IF NOT EXISTS idx_episodes_plot ON episodes(plot_id);
CREATE INDEX IF NOT EXISTS idx_chats_plot ON chats(plot_id);
CREATE INDEX IF NOT EXISTS idx_messages_chat ON messages(chat_id, created_at);
CREATE INDEX IF NOT EXISTS idx_memories_scope ON memories(plot_id, chat_id);
CREATE INDEX IF NOT EXISTS idx_sourcebook_entries_scope ON sourcebook_entries(plot_id, enabled, priority);
"""


def get_data_dir() -> Path:
    override = os.getenv("LORE_DATA_DIR")
    base = Path(override).expanduser() if override else Path(os.getenv("LOCALAPPDATA", Path.home() / ".local" / "share")) / "DaniyalLOREChat"
    base.mkdir(parents=True, exist_ok=True)
    return base


def get_database_path() -> Path:
    path = Path(os.getenv("LORE_DB_PATH")).expanduser() if os.getenv("LORE_DB_PATH") else get_data_dir() / "lore_chat.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def connect() -> sqlite3.Connection:
    connection = sqlite3.connect(get_database_path(), timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    return connection


def initialize_database() -> None:
    with connect() as connection:
        connection.executescript(SCHEMA)
        connection.commit()


def fetch_one(query: str, parameters: tuple = ()):
    with connect() as connection:
        row = connection.execute(query, parameters).fetchone()
        return dict(row) if row else None


def fetch_all(query: str, parameters: tuple = ()):
    with connect() as connection:
        return [dict(row) for row in connection.execute(query, parameters).fetchall()]


def execute(query: str, parameters: tuple = ()) -> int:
    with connect() as connection:
        cursor = connection.execute(query, parameters)
        connection.commit()
        return cursor.rowcount
