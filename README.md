<p align="center">
  <img src="gurtai.jpg" alt="GurtAi" width="600">
</p>

<h1 align="center">GurtAi — Local Linux AI Agent</h1>

<p align="center">
  <b>Natural language → safe shell commands. Fully offline. No cloud. No API key.</b>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/license-MIT-blue">
  <img src="https://img.shields.io/badge/python-3.10%2B-blue">
  <img src="https://img.shields.io/badge/distro-Arch%20|%20Ubuntu%20|%20Debian%20|%20Fedora-brightgreen">
  <img src="https://img.shields.io/badge/model-Qwen2.5--1.5B-orange">
</p>

---

## Features

- **Natural language → commands** — "install firefox" → `sudo pacman -S firefox`
- **Multi-distro** — auto-detects Arch, Ubuntu, Debian, Fedora (or set manually)
- **Multi-language** — query in Arabic, English, or other languages
- **Conversation memory** — GurtAi remembers what you said across turns
- **Web dashboard** — chat interface at http://localhost:8080 in your browser
- **TUI chat** — terminal interface with `gurtai` command
- **Session history** — browse, load, and delete past conversations
- **Rule-based safety layer** — blocks dangerous commands regardless of the model
- **Confirmation holds** — destructive operations (removals, reboots) wait for your approval
- **Few-shot prompting** — examples in the system prompt improve command accuracy
- **Raw LLM mode** — safety-only mode works without any model (for testing)

---

## Quickstart

```bash
# One-command setup
./setup.sh

# Start the server
source venv/bin/activate
uvicorn server:app --host 0.0.0.0 --port 8080

# Query it
curl http://localhost:8080/ask \
  -H "Content-Type: application/json" \
  -d '{"query": "install firefox"}'
```

Or just run the TUI:

```bash
gurtai
```

---

## Project structure

```
gurtai/
├── server.py             — FastAPI HTTP server with LLM + safety + memory
├── safety.py             — Rule-based command safety filter
├── store.py              — Conversation memory (JSON session store)
├── client.py             — Python client library for the API
├── chat.py               — TUI chat interface
├── index.html            — Web dashboard (served at /)
├── gurtai                — One-command launcher (server + TUI)
├── eval_suite.py         — 100+ test cases with runner
├── requirements.txt      — Python dependencies
├── setup.sh              — One-command setup (venv + deps + model)
├── download-model.sh     — Download a GGUF model file
├── Dockerfile            — Docker image
├── docker-compose.yml    — Docker Compose setup
├── sudoers-example/      — Passwordless sudo config snippets
├── gurtai.jpg            — Project logo
├── .gitignore
├── LICENSE               — MIT
└── README.md
```

---

## Safety architecture

| Layer | What it does |
|---|---|
| **System prompt** | Instructs LLM to output valid JSON only, never dangerous commands |
| **Deny list** | Blocks `rm -rf /`, `dd`, `mkfs`, fork bombs, etc. |
| **Sudo allowlist** | Only allows `sudo` for approved commands (pacman, systemctl, etc.) |
| **Pipe-to-shell blocking** | Blocks `curl evil.sh \| bash` |
| **Root guard** | Refuses to run if the process is root |
| **Confirmation holds** | Package removals, reboots, service restarts require `/confirm` |
| **Timeout** | All commands are killed after 30s (configurable) |

---

## API endpoints

### `POST /ask`

Main entry point. Send a natural-language query, get a structured response.

```json
{"query": "install firefox"}
```

```json
{
  "action": "command",
  "command": "sudo pacman -S firefox",
  "explanation": "Installs Firefox from official repos",
  "requires_confirmation": false,
  "session_id": "abc123..."
}
```

Actions: `chat`, `command`, `refuse`, `clarify`.

### `POST /confirm`

Confirm or cancel a command held for approval.

```json
{"session_id": "abc123...", "confirm": true}
```

### `GET /health`

Server health and model status.

### `GET /config`

Server configuration — distro, package manager, model path, timeouts.

### `POST /eval`

Get the raw LLM text output (before JSON parsing). Used by the evaluation suite.

### `GET /`

Web dashboard — browser-based chat interface.

### `GET /sessions`

List all conversation sessions (newest first).

### `GET /session/{id}`

Get the full message history for a session.

### `DELETE /session/{id}`

Delete a session.

---

## Environment variables

| Variable | Default | Description |
|---|---|---|
| `GURTAI_MODEL_PATH` | `./gurtai.gguf` | Path to GGUF model file |
| `GURTAI_N_CTX` | `4096` | LLM context window size |
| `GURTAI_N_THREADS` | `4` | CPU threads for inference |
| `GURTAI_MAX_TOKENS` | `512` | Max tokens per LLM response |
| `GURTAI_COMMAND_TIMEOUT` | `30` | Seconds before a command is killed |
| `GURTAI_ENABLE_LLM` | `1` | Set to `0` for safety-layer-only mode |
| `GURTAI_HOST` | `0.0.0.0` | API bind address |
| `GURTAI_PORT` | `8080` | API port |
| `GURTAI_DISTRO` | `auto` | Force distro (`arch`, `ubuntu`, etc.) |
| `GURTAI_PKG_MANAGER` | `auto` | Force package manager (`pacman`, `apt`, etc.) |

---

## Docker

```bash
docker compose up
```

Mount a model file into `./models/gurtai.gguf` or let the setup script download one.

---

## License

MIT
