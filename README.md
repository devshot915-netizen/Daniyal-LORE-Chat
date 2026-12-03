# Daniyal-LORE-Chat

**Your World. Your Characters. Your Stories.**

LORE Chat is an original, local-first storytelling application for Windows and modern browsers. It is built around reusable fictional worlds (**Plots**), character profiles, player-side Chat Profiles, Episodes, Sourcebooks and locally generated roleplay.

The browser and native desktop frontends share one FastAPI + SQLite backend and one Ollama runtime. Both use the same local data directory.

## Product principles

- **Local-first:** story generation uses Ollama on the user's own computer.
- **No cloud fallback:** when Ollama or a selected model is unavailable, the application reports an error instead of sending private story data to an external model.
- **Player agency:** AI suggestions are optional. The application does not send suggestions or accept story endings without the user's action.
- **Continuity:** Sourcebooks, scoped memories, summaries, scene state and relationship records help the model preserve established story facts.
- **Private by default:** the local Discover view is a personal library, not a public community feed or ranking.

## Implemented functionality

### Plot Creator

The browser Creator has seven tabs:

1. **Prompt:** Plot title, description, main prompt, Character Profiles and player Chat Profiles.
2. **Sourcebook:** reusable world knowledge with categories, priorities and up to five trigger keywords per entry.
3. **Style:** point of view, tense, response length, dialogue balance, pacing, atmosphere and narrative intensity controls.
4. **Plugins:** enable or disable optional story systems per Plot.
5. **Episode:** opening scenes and default Episode selection.
6. **About:** local Plot metadata, genre, tags, cover art and credits.
7. **Setup:** default story model, Chat Profile, Episode, context size and startup behavior.

Limits enforced by the API include 10 Character Profiles, 5 player Chat Profiles and 5 Episodes per Plot.

### Local AI and model management

- Multiple local engines through a shared adapter: Ollama native API and OpenAI-compatible local servers such as LM Studio, Jan and llama.cpp server.
- Provider-qualified model IDs keep models with identical names on different engines distinct.
- Separate Primary Story Model and Utility Model slots; each slot can use a model from a different local engine.
- Localhost-only endpoint validation. Non-loopback and cloud URLs are rejected by the backend.
- Administrator-only engine management, GGUF import and default model-slot configuration.
- First-run administrator password, PBKDF2-HMAC-SHA256 password hashing, expiring sessions and failed-login backoff.
- Select a local GGUF/GGML file with the browser file picker or the native Windows file dialog. The browser uploads it to the local backend, which imports it into Ollama; no model weights are downloaded by LORE Chat.
- Streaming story responses and message persistence.
- Anti-repetition retry for responses that closely duplicate recent assistant output.

**Useful local runtimes**

- [Ollama for Windows](https://ollama.com/download/windows) — native Ollama runtime and GGUF importer.
- [LM Studio for Windows](https://lmstudio.ai/download?os=windows) — local model manager with an OpenAI-compatible localhost API.
- [Jan for Windows](https://jan.ai/download) — another local model manager with an OpenAI-compatible API.
- [llama.cpp releases](https://github.com/ggml-org/llama.cpp/releases) — lower-level local server and GGUF runtime.

**Suggested starting models for a 4 GB NVIDIA GPU**

- Qwen3-4B-Instruct-2507 Q4_K_M (about 2.5 GB): use as the main storytelling model when it is already available on the computer. [Model page](https://huggingface.co/bartowski/Qwen_Qwen3-4B-Instruct-2507-GGUF).
- Qwen3-1.7B Q4_K_M (about 1.28 GB): smaller and lighter for Utility Model tasks or faster draft replies. [Direct GGUF file](https://huggingface.co/ggml-org/Qwen3-1.7B-GGUF/resolve/main/Qwen3-1.7B-Q4_K_M.gguf).

These are starting points, not guaranteed speed benchmarks. Actual token speed depends on CPU, GPU driver, available VRAM, context length and backend settings. Start at 4096 context and test before raising it.

### Chat and continuity

- Create, rename, archive, delete and export conversations (TXT, Markdown or JSON).
- Edit messages, regenerate the latest answer, branch a conversation from a selected message and bookmark messages.
- Story Memory records with priority, confidence, pinning and verification.
- Optional AI memory extraction. Candidates remain pending until explicitly approved.
- Rolling conversation summary, timeline events, scene-state storage and character relationship records.
- Smart Replies and Story Choices. These are inserted into the composer for review; they are never sent automatically.
- Character-by-character narrative rendering: assistant replies using @CharacterName: and @: are split into speaker blocks. Each registered character displays their own avatar and expandable appearance/personality/background profile while speaking.

### Optional story Plugins

The browser runtime includes:

- Info Box and per-Plot field visibility settings.
- Quest Board, manual quests and reviewable AI quest suggestions.
- In-world Calendar and Clock with reason-based time advancement.
- D20 rolls with stored results and history.
- Character-to-character and player-to-character fictional texting.
- Private character diary drafts with approval controls.
- Character Tier List and rank assignments.
- Event Cuts gallery using locally uploaded artwork.
- Story Ending suggestions with accept, reject or continue decisions.

A Plugin is gated by the configuration saved for its Plot. Optional systems do not silently turn on for other worlds.

### Visual Novel mode and local media

- Upload PNG, JPG, WEBP or GIF images up to 15 MB.
- Character artwork, Episode illustrations, Plot media and Event Cut images are stored in the local application data directory.
- Visual Novel mode lets the user stage a background and up to three character portraits from the Plot's local media.
- Character dialogue and narration can be previewed in the scene stage.

### Frontends

- **Browser:** responsive dark interface with English/Persian direction toggle. The Creator, continuity dashboard, runtime Plugins, story suggestions, character speaker cards and Visual Novel view are browser-first.
- **Desktop:** native PySide6 interface for Plot creation, core Creator tabs, character and player profiles, Sourcebooks, Style, Plugin configuration, Episodes, About, Setup, local chats, a live character roster that highlights current speakers, model settings and GGUF import. The extended Plugin runtime and Visual Novel staging are not yet at full browser parity.

## Administrator panel

On first launch, open **Settings** and create the administrator password. Use the private password supplied to the owner, or choose another unique password with at least 12 characters. The password is never embedded in the repository or stored as plaintext.

The administrator panel controls:
- Add/edit/test/remove local AI engine connections.
- Choose the Primary Story Model and Utility Model.
- Change the default context setting.
- Choose a GGUF/GGML model file and import it into Ollama.

Normal chat access and read-only local model discovery do not require administrator login. Sensitive engine-management and model-import endpoints enforce the administrator session at the backend, not just in the UI. Administrator sessions expire after 12 hours. Locking the panel invalidates the session.

## Requirements

- Python 3.11+
- Windows 10 or later for the provided .bat launchers.
- Ollama for local AI generation.
- At least one model installed in Ollama, or an existing compatible GGUF/GGML file to import.

The repository does not include model weights.

## Run the browser version

1. Install Python 3.11 or newer.
2. Double-click start_web.bat.
3. The launcher creates .venv, installs dependencies, starts the backend on 127.0.0.1:8000 and opens the browser.
4. Open **Settings** to check Ollama and configure the Primary and Utility Model slots.

## Run the desktop version

1. Install Python 3.11 or newer.
2. Double-click start_desktop.bat.
3. The launcher creates .venv, installs dependencies, starts or reuses the same local backend and launches the PySide6 application.

The browser and desktop frontends use the same database. Close the other frontend before changing database files manually.

## Import an existing GGUF model

Open **Settings → Import an existing GGUF** in either frontend. Select a model file already on the computer and enter an Ollama tag. LORE Chat invokes the local Ollama CLI to create the model. The import operation uses a temporary hard link beside the selected file and removes its temporary files afterwards.

Alternatively, create a Modelfile containing:

~~~text
FROM C:/path/to/your-model.gguf
~~~

Then run:

~~~powershell
ollama create my-local-model -f Modelfile
ollama list
~~~

The path and model tag depend on the files installed locally.

## Local data and backups

By default, the database and uploaded media are stored under:

~~~text
%LOCALAPPDATA%\DaniyalLOREChat
~~~

Set LORE_DATA_DIR to use another data directory, or LORE_DB_PATH to select an explicit SQLite database path. Set OLLAMA_HOST only when intentionally using another Ollama endpoint.

Back up the complete data directory while the application is closed. It contains the SQLite database, WAL files (when present), and local media.

## API overview

The local FastAPI service exposes endpoints for:

- Plots, Character Profiles, Chat Profiles, Episodes, Sourcebooks and Sourcebook entries.
- Plot Creator sections, media uploads and Creator overview.
- Ollama status, model import and model-slot configuration.
- Chat streaming, history, editing, branching, bookmarks and export.
- Memories, AI memory candidates, summaries, timeline, scene state and relationships.
- Story Plugins, including quests, clock, dice, texting, diary, tier lists, event cuts and endings.
- Smart Reply and Story Choice suggestions.

Interactive API documentation is available at http://127.0.0.1:8000/docs while the local backend is running.

## Tests

Run from the repository root:

~~~powershell
python -m pip install -r requirements.txt
python -m pytest -q
python -m compileall -q backend desktop tests
node --check web/assets/app.js
~~~

GitHub Actions runs Python compilation, the test suite and browser JavaScript syntax checks on pushes and pull requests to main.

## Security and privacy notes

- The provided launchers bind the backend to 127.0.0.1, not a public interface.
- Do not expose the local API to your network or the internet.
- GGUF weights, SQLite user data, private conversations, local media and build artifacts must never be committed.
- LORE Chat does not send story content to a cloud model or use a paid API as a fallback.
- This repository currently provides source code and launch scripts; a signed Windows installer/standalone EXE has not yet been produced.

## License

MIT. This is an independent project. Zeta AI is used only as a public feature/workflow reference; LORE Chat has original code, UI, assets and product identity.
