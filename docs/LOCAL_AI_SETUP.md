# Local AI setup for LORE Chat

This guide is tuned for the current target computer:

- Windows 10
- NVIDIA GTX 1650 Ti / GTX 1650-class GPU with 4 GB VRAM
- 16 GB system RAM

Actual generation speed depends on the CPU, NVIDIA driver, available VRAM, context length, and the local inference engine. The suggested model sizes are practical starting points, not token-per-second guarantees.

## Recommended model arrangement

| Slot | Model | Approximate file size | Purpose |
| --- | --- | ---: | --- |
| Primary Story Model | Qwen3-4B-Instruct-2507 Q4_K_M | 2.5 GB | Better character dialogue, scene continuity and narrative quality |
| Utility Model | Qwen3-1.7B Q4_K_M | 1.28 GB | Smaller model for short summaries, Smart Replies and memory extraction |

The Qwen3-4B file is already used by the separate Local Image Creator setup. Reuse that existing file; do not download another copy unless it is missing or damaged.

- Existing main model reference: [Qwen3-4B-Instruct-2507 GGUF](https://huggingface.co/bartowski/Qwen_Qwen3-4B-Instruct-2507-GGUF)
- Optional smaller model file: [Qwen3-1.7B-Q4_K_M.gguf (1.28 GB)](https://huggingface.co/ggml-org/Qwen3-1.7B-GGUF/resolve/main/Qwen3-1.7B-Q4_K_M.gguf)

For the fastest first test, use Qwen3-1.7B Q4_K_M as the only model. For better roleplay, use the existing 4B Instruct model as Primary and test the 1.7B model as Utility. If model switching causes memory pressure, use the same installed model in both slots.

Start with a 4096-token context. Do not select 8192 until the machine has been tested with a long conversation. A 2.5 GB model file does not mean the complete runtime will use only 2.5 GB of VRAM: the runtime, context cache and other applications also need memory.

## Option A: Ollama (recommended for model-file import)

1. Install [Ollama for Windows](https://ollama.com/download/windows). The official Windows installer supports Windows 10 or later.
2. Start LORE Chat and open **Settings**.
3. Create the Administrator password on first launch, or unlock the panel with the password already configured.
4. Under **Import an existing GGUF model**, choose the model file from the Windows file picker.
5. Give it a simple local tag, such as **qwen3-4b-lore** or **qwen3-1.7b-fast**.
6. Select **Import Model** and wait for Ollama to register the file.
7. Refresh the model list and assign the model to the Primary or Utility slot.

LORE does not download the model weights during this operation. It imports the file selected by the owner.

## Option B: LM Studio (separate local model manager)

1. Install [LM Studio for Windows](https://lmstudio.ai/download?os=windows).
2. Download or open a GGUF model inside LM Studio and load it.
3. Open its **Developer** page and start the local API server.
4. In LORE Chat, unlock the Administrator panel.
5. Add a local engine:
   - Name: **LM Studio**
   - API type: **OpenAI-compatible local API**
   - Address: **http://127.0.0.1:1234/v1**
6. Test the connection and choose one of the returned model IDs in the model slots.

LM Studio's local OpenAI-compatible API uses port 1234 by default. Keep its server bound to localhost; do not enable network sharing for this single-computer setup.

## Other supported local servers

The local adapter also accepts these loopback OpenAI-compatible endpoints:

| Runtime | Local address |
| --- | --- |
| Jan | **http://127.0.0.1:1337/v1** |
| llama.cpp server | **http://127.0.0.1:8080/v1** |

The relevant local server must be installed, have a model loaded, and be running before using **Test Connection** in LORE Chat. Jan and llama.cpp can use the same compatible GGUF model files.

## Administrator access and ordinary users

- The Administrator panel controls engine connections, model slots and model imports.
- The first-run password is stored as a salted PBKDF2-HMAC-SHA256 hash; the plaintext password is not saved in SQLite or committed to GitHub.
- Administrator sessions expire after 12 hours. Locking the panel invalidates the session.
- The backend checks the session on sensitive routes. Hiding controls in the user interface alone is not the security boundary.
- Ordinary chat use and read-only model discovery remain available without Administrator access.
- LORE only accepts loopback local AI server addresses. Cloud URLs and other network hosts are rejected by the backend.

## Performance tips

- Keep the starting context at 4096.
- Close or unload the image-generation model while running a larger story model if GPU memory is tight.
- Avoid loading both story and utility models into VRAM simultaneously when the 4 GB GPU runs out of memory.
- Use the 1.7B model for speed-sensitive utility tasks; use the 4B Instruct model for higher-quality story responses.
- Keep the local server on the same computer and avoid network or cloud endpoints.

## Important privacy note

The model file, conversations and local media are private local files. Never commit model weights or personal story databases to the GitHub repository.
