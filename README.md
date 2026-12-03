# Daniyal-LORE-Chat

**Your World. Your Characters. Your Stories.**

LORE Chat is an original, local-first storytelling application for Windows and modern browsers. It is designed around reusable fictional worlds (Plots), character profiles, player-side Chat Profiles, Episodes, Sourcebooks and locally generated roleplay.

This repository contains the shared FastAPI + SQLite backend and two frontends:
- **Desktop:** PySide6 native Windows application.
- **Browser:** responsive HTML, CSS and JavaScript served by the local backend.

Both frontends use the same local database and the same Ollama runtime. The application does not require a cloud model, paid API, telemetry, account or advertising.

## Current foundation status

Implemented in the initial foundation:
- FastAPI backend bound to localhost by the provided launcher, with duplicate-instance and port-conflict checks.
- SQLite database with foreign keys, WAL mode and persistent local data.
- Plot creation, listing, editing and deletion.
- Separate Character Profile (limit 10) and player Chat Profile (limit 5) records.
- Episode creation (limit 5) with default Episode selection.
- Sourcebook and keyword-entry storage (up to five keywords per entry).
- Initial keyword-based Sourcebook retrieval with priority and always-active entries.
- Local Ollama status/model discovery and streamed chat endpoint.
- Prompt rules for @CharacterName: dialogue, *actions*, and @: narration.
- Responsive browser starter with English/Persian direction toggle.
- PySide6 desktop starter sharing the same API and database.
- Initial tests for Sourcebook matching and player-control prompt rules.

Not yet complete: the full seven-tab Creator, multi-layer memory extraction/dashboard, all story Plugins, visual novel mode, complete chat editing/branching/export, EXE installer and production packaging. These will be implemented in later phases.

## Requirements

- Python 3.11+
- Windows 10 or later for the intended desktop target.
- Ollama for local AI generation.
- A local model imported into Ollama. The app does not download model weights automatically.

## Run the browser version

1. Install Python 3.11 or newer.
2. Double-click start_web.bat.
3. The launcher creates a virtual environment, installs Python dependencies, starts the API on 127.0.0.1:8000 if it is not already running, and opens the browser.
4. Open Settings to check the Ollama connection and installed models.

## Run the desktop starter

Double-click start_desktop.bat. It prepares the same environment, starts or reuses the shared backend without opening a browser, and launches the PySide6 interface. Both frontends use the same local database.

## Import an existing GGUF model into Ollama

LORE Chat does not need to download the user's existing model file again. Create a text file named Modelfile next to the selected GGUF file and point FROM to its full path:

~~~text
FROM C:/path/to/Qwen3-4B-Instruct-2507-Q4_K_M.gguf
~~~

Then run:

~~~powershell
ollama create qwen3-4b-lore -f Modelfile
ollama list
~~~

The exact file path depends on where the existing GGUF is stored. The app lists model names reported by the local Ollama server; it does not assume a model tag exists.

## Local data

By default, data is stored in %LOCALAPPDATA%\DaniyalLOREChat on Windows. Set LORE_DATA_DIR to use another directory, or LORE_DB_PATH to select an explicit SQLite database path. Set OLLAMA_HOST only when intentionally using another local Ollama endpoint.

## API overview

- GET /api/health
- GET /api/plots, POST /api/plots
- GET /api/plots/{plot_id}
- PUT /api/plots/{plot_id}, DELETE /api/plots/{plot_id}
- GET/POST /api/plots/{plot_id}/characters
- GET/POST /api/plots/{plot_id}/chat-profiles
- GET/POST /api/plots/{plot_id}/episodes
- GET/POST /api/plots/{plot_id}/sourcebooks
- POST /api/sourcebooks/{sourcebook_id}/entries
- POST /api/chats?plot_id=...
- GET /api/chats, GET /api/chats/{chat_id}/messages
- POST /api/chats/{chat_id}/messages/stream
- GET /api/ollama/status

## Tests

Run pytest from the repository root.

## Security and privacy notes

- The provided launchers bind the API to 127.0.0.1, not a public interface.
- Do not expose the local API to your network or the internet.
- GGUF weights, SQLite user data, private conversations, local media and build artifacts must never be committed.
- No cloud model is used as a fallback. A missing or unavailable local model produces an error, not fabricated AI output.

## License

MIT. This is an independent project. Zeta AI is used only as a public feature/workflow reference; LORE Chat has original code, UI, assets and product identity.
