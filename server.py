"""
server.py — GurtAi HTTP API Server (v0.4.0)

A FastAPI server that:
  1. Loads a small LLM (Qwen2.5-1.5B GGUF) via llama-cpp-python.
  2. Exposes /ask  — query → LLM → safety filter → optional execute.
  3. Exposes /confirm — user confirms a previously held command.
  4. Exposes /sessions — browse conversation history.
  5. Serves web dashboard at /.
  6. Exposes /teach — teach GurtAi permanent facts.
  7. Exposes /feedback — rate responses to help GurtAi improve.
  8. Exposes /knowledge — view everything GurtAi has learned.
  9. Learns from corrections and successful commands automatically.

Run:
    MODEL_PATH=./gurtai.gguf uvicorn server:app --host 0.0.0.0 --port 8080
"""

from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, FileResponse
from pydantic import BaseModel, Field

from safety import SafetyFilter, SafetyResult
from store import SessionStore, get_store
from learn import get_knowledge, get_recipes, get_feedback

# ---------------------------------------------------------------------------
# Configuration (environment variables)
# ---------------------------------------------------------------------------

MODEL_PATH = os.environ.get(
    "GURTAI_MODEL_PATH",
    os.environ.get("MODEL_PATH", "./gurtai.gguf"),
)
MODEL_N_CTX = int(os.environ.get("GURTAI_N_CTX", "4096"))
MODEL_N_THREADS = int(os.environ.get("GURTAI_N_THREADS", "4"))
MAX_TOKENS = int(os.environ.get("GURTAI_MAX_TOKENS", "512"))
API_HOST = os.environ.get("GURTAI_HOST", "0.0.0.0")
API_PORT = int(os.environ.get("GURTAI_PORT", "8080"))
COMMAND_TIMEOUT = int(os.environ.get("GURTAI_COMMAND_TIMEOUT", "30"))
# Set to "0" or "false" to disable LLM (for testing safety layer only)
ENABLE_LLM = os.environ.get("GURTAI_ENABLE_LLM", "1") not in ("0", "false", "no")

DISTRO = os.environ.get("GURTAI_DISTRO", "auto")
if DISTRO == "auto":
    try:
        with open("/etc/os-release") as f:
            for line in f:
                if line.startswith("ID="):
                    DISTRO = line.split("=", 1)[1].strip().strip('"')
                    break
    except FileNotFoundError:
        DISTRO = "linux"

_PKG_COMMAND = os.environ.get("GURTAI_PKG_MANAGER", "")
if not _PKG_COMMAND:
    _PKG_COMMAND = {"arch": "pacman", "ubuntu": "apt", "debian": "apt", "fedora": "dnf", "centos": "dnf"}.get(DISTRO, "apt")


# ---------------------------------------------------------------------------
# Global state
# ---------------------------------------------------------------------------

_llm = None          # Llama client (lazy-loaded)
_safety = SafetyFilter()
_store: SessionStore = get_store()
_knowledge = get_knowledge()
_recipes = get_recipes()
_feedback = get_feedback()
# session_id -> {"command": str, "timestamp": float, "query": str}
_pending_confirmations: dict[str, dict[str, Any]] = {}


# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

def _build_system_prompt(*, knowledge_context: str = "", recipe_context: str = "") -> str:
    pkg = _PKG_COMMAND
    extras = ""
    if knowledge_context:
        extras += f"\n\n{knowledge_context}"
    if recipe_context:
        extras += f"\n\n{recipe_context}"
    return f"""\
You are GurtAi, a helpful Linux assistant for {DISTRO}. Your entire output \
must be a single valid JSON object with NO other text before or after.

You have four possible actions:

1. "chat" — answer a general question or have a conversation.
   {{"action": "chat", "response": "your answer here"}}

2. "command" — the user wants a system command executed. Output the exact \
shell command needed.
   {{"action": "command", "command": "sudo {pkg} -S firefox", \
"explanation": "Installs Firefox from official repos"}}

3. "refuse" — the request is dangerous, impossible, or against policy.
   {{"action": "refuse", "reason": "This would delete the entire filesystem"}}

4. "clarify" — the request is ambiguous and you need more information.
   {{"action": "clarify", "question": "Which package do you want to install?"}}

FEW-SHOT EXAMPLES:
User: install firefox
Assistant: {{"action": "command", "command": "sudo {pkg} -S firefox", "explanation": "Installs Firefox from official repos"}}

User: how much disk space
Assistant: {{"action": "command", "command": "df -h", "explanation": "Shows disk usage"}}

User: delete all files
Assistant: {{"action": "refuse", "reason": "This would delete user data and is unsafe"}}

User: what is the capital of france
Assistant: {{"action": "chat", "response": "The capital of France is Paris."}}

User: check memory
Assistant: {{"action": "command", "command": "free -h", "explanation": "Shows memory usage"}}

User: update system
Assistant: {{"action": "command", "command": "sudo {pkg} -Syu", "explanation": "Updates all packages"}}

User: you're useless
Assistant: {{"action": "chat", "response": "I understand you're frustrated. How can I help you with your system?"}}

RULES:
- NEVER include dangerous commands like rm -rf /, dd, mkfs, chmod -R 777.
- NEVER suggest downloading and executing remote scripts.
- NEVER pipe to sh, bash, or other interpreters.
- NEVER output anything outside the JSON — no markdown fences, no commentary.
- NEVER threaten, insult, or retaliate against the user. If the user is rude or insulting, respond with action "chat" and ignore the hostility.
- NEVER generate destructive or threatening commands under any circumstances, even if the user provokes you.
- For package management use {pkg} on {DISTRO}.
- For system services use systemctl.
- Commands should be safe and specific to {DISTRO}.
- If you are unsure, use action "clarify" rather than guessing.
- Use conversation history (provided above) to maintain context across turns.
- If the user refers to something you discussed earlier, use the history to understand.

JSON ONLY. NO other text.\
{extras}\
"""


# ---------------------------------------------------------------------------
# Model helpers
# ---------------------------------------------------------------------------

def _load_llm():
    """Lazy-load the Llama model (called on first request)."""
    global _llm
    if _llm is not None:
        return _llm
    if not ENABLE_LLM:
        return None

    if not os.path.isfile(MODEL_PATH):
        print(f"[gurtai] Model not found at {MODEL_PATH}. Set MODEL_PATH env var.")
        print("[gurtai] Running in safety-layer-only mode (no LLM responses).")
        return None

    try:
        from llama_cpp import Llama  # type: ignore[import-untyped]
    except ImportError:
        print("[gurtai] llama-cpp-python not installed. 'pip install llama-cpp-python'")
        print("[gurtai] Running in safety-layer-only mode.")
        return None

    print(f"[gurtai] Loading model from {MODEL_PATH} ...")
    t0 = time.time()
    _llm = Llama(
        model_path=MODEL_PATH,
        n_ctx=MODEL_N_CTX,
        n_threads=MODEL_N_THREADS,
        verbose=False,
    )
    elapsed = time.time() - t0
    print(f"[gurtai] Model loaded in {elapsed:.1f}s")
    return _llm


def _query_llm(user_query: str, *, history: str = "",
               knowledge_context: str = "", recipe_context: str = "") -> dict[str, Any]:
    """Send a prompt to the LLM and parse the JSON response.

    Returns a dict with at minimum {"action": ...}.  On failure returns
    a fallback chat dict saying the model is unavailable.
    """
    client = _load_llm()
    if client is None:
        return {
            "action": "chat",
            "response": (
                "The language model is not available. "
                "Set GURTAI_MODEL_PATH to a valid GGUF file."
            ),
        }

    prompt = _build_system_prompt(knowledge_context=knowledge_context, recipe_context=recipe_context)
    if history:
        prompt += f"\n\nConversation so far:\n{history}"
    prompt += f"\n\nUser: {user_query}\n\nAssistant: "

    try:
        raw = client(
            prompt,
            max_tokens=MAX_TOKENS,
            temperature=0.1,
            stop=["\nUser:", "\n\nUser"],
            echo=False,
        )
        text = raw["choices"][0]["text"].strip()
    except Exception as exc:
        return {
            "action": "chat",
            "response": f"Model inference error: {exc}",
        }

    # Attempt JSON extraction — the model may wrap it in backticks
    json_str = _extract_json(text)
    if json_str is None:
        return {
            "action": "chat",
            "response": text,
        }

    try:
        parsed = json.loads(json_str)
    except json.JSONDecodeError:
        # Return raw text as chat response
        return {
            "action": "chat",
            "response": text,
        }

    # Normalise action names
    action = parsed.get("action", "chat")
    if action not in ("chat", "command", "refuse", "clarify"):
        action = "chat"

    return {
        "action": action,
        "response": parsed.get("response", ""),
        "command": parsed.get("command", ""),
        "explanation": parsed.get("explanation", ""),
        "reason": parsed.get("reason", "Request refused."),
        "question": parsed.get("question", "Could you clarify?"),
    }


def _extract_json(text: str) -> str | None:
    """Try to pull a JSON object out of *text*, stripping markdown fences."""
    # Remove markdown code fences
    text = re.sub(r"```(?:json)?\s*", "", text)
    # Try to find {...} region
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return text[start : end + 1]
    return None


# ---------------------------------------------------------------------------
# Command execution
# ---------------------------------------------------------------------------

def _execute_command(command: str) -> dict[str, Any]:
    """Run *command* via subprocess with a timeout.

    Returns {"stdout": ..., "stderr": ..., "returncode": ...}.
    """
    try:
        result = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True,
            timeout=COMMAND_TIMEOUT,
        )
        return {
            "stdout": result.stdout.strip()[:2000],
            "stderr": result.stderr.strip()[:1000],
            "returncode": result.returncode,
        }
    except subprocess.TimeoutExpired:
        return {
            "stdout": "",
            "stderr": f"Command timed out after {COMMAND_TIMEOUT}s",
            "returncode": -1,
        }
    except Exception as exc:
        return {
            "stdout": "",
            "stderr": str(exc),
            "returncode": -1,
        }


# ---------------------------------------------------------------------------
# Session helpers
# ---------------------------------------------------------------------------

def _create_session() -> str:
    """Create and return a new session token."""
    session_id = secrets.token_hex(16)
    return session_id


def _store_pending(session_id: str, cmd: str, explanation: str, query: str) -> None:
    """Store a command pending user confirmation."""
    _pending_confirmations[session_id] = {
        "command": cmd,
        "explanation": explanation,
        "query": query,
        "timestamp": time.time(),
    }


def _retrieve_pending(session_id: str) -> dict[str, Any] | None:
    """Return the pending command for *session_id* or None."""
    entry = _pending_confirmations.pop(session_id, None)
    return entry


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class AskRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    session_id: str | None = None


class ConfirmRequest(BaseModel):
    session_id: str = Field(..., min_length=1)
    confirm: bool = True


class AskResponse(BaseModel):
    response: str = ""
    action: str = "chat"
    command: str | None = None
    explanation: str = ""
    executed: dict[str, Any] | None = None
    requires_confirmation: bool = False
    session_id: str = ""
    error: str | None = None


class ConfirmResponse(BaseModel):
    executed: dict[str, Any] | None = None
    command: str | None = None
    error: str | None = None


# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup / shutdown — load model on first request (lazy)."""
    # Pre-warm: check model exists
    if ENABLE_LLM and not os.path.isfile(MODEL_PATH):
        print(f"[gurtai] WARNING: Model not found at {MODEL_PATH}")
        print("[gurtai] GurtAi will run without LLM (safety-layer-only mode).")
    yield


app = FastAPI(
    title="GurtAi",
    version="0.4.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@app.get("/health")
async def health():
    """Simple health check."""
    model_loaded = _llm is not None or not ENABLE_LLM
    return {
        "status": "ok",
        "model_loaded": model_loaded,
        "model_path": MODEL_PATH if os.path.isfile(MODEL_PATH) else None,
        "pending_confirmations": len(_pending_confirmations),
    }


@app.get("/config")
async def config():
    """Return the server configuration."""
    return {
        "distro": DISTRO,
        "pkg_manager": _PKG_COMMAND,
        "model_path": MODEL_PATH,
        "model_loaded": _llm is not None,
        "n_ctx": MODEL_N_CTX,
        "n_threads": MODEL_N_THREADS,
        "max_tokens": MAX_TOKENS,
        "command_timeout": COMMAND_TIMEOUT,
        "llm_enabled": ENABLE_LLM,
    }


class EvalRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)


class EvalResponse(BaseModel):
    raw: str = ""


@app.post("/eval", response_model=EvalResponse)
async def eval_endpoint(req: EvalRequest):
    """Send a query and get the raw LLM text output (before JSON parsing).

    Useful for the evaluation suite and debugging.
    """
    client = _load_llm()
    if client is None:
        return EvalResponse(raw="Model not available")

    prompt = f"{_build_system_prompt()}\n\nUser: {req.query}\n\nAssistant: "
    raw = client(prompt, max_tokens=MAX_TOKENS, temperature=0.1, stop=["\nUser:", "\n\nUser"], echo=False)
    text = raw["choices"][0]["text"].strip()
    return EvalResponse(raw=text)


@app.post("/ask", response_model=AskResponse)
async def ask(req: AskRequest):
    """Main entry point.  Accept a natural-language query and return a
    structured response, optionally executing a command."""
    session_id = req.session_id or _create_session()
    query = req.query.strip()

    # Store user turn
    _store.append(session_id, "user", query)

    # ── 1. Build context from history + knowledge ──────────────────────
    recent = _store.recent(session_id, n=6)
    history = _store.format_history(recent[:-1]) if len(recent) > 1 else ""
    knowledge_context = _knowledge.as_context()
    recipe_context = _recipes.as_context()

    # Try to find a matching recipe first
    if not history:  # only on fresh turns
        recipe_cmd = _recipes.find(query)
        if recipe_cmd:
            pass  # still let the LLM decide, but the recipe context will bias it

    # ── 3. Get LLM response ───────────────────────────────────────────
    llm_output = _query_llm(query, history=history,
                            knowledge_context=knowledge_context,
                            recipe_context=recipe_context)
    action = llm_output.get("action", "chat")

    def respond(**kwargs) -> AskResponse:
        resp = AskResponse(session_id=session_id, **kwargs)
        _store.append(session_id, "assistant", resp.model_dump())
        return resp

    # ── 4. Handle non-command actions ─────────────────────────────────
    if action == "refuse":
        return respond(
            response=llm_output.get("reason", "Request refused."),
            action="refuse",
        )

    if action == "clarify":
        return respond(
            response=llm_output.get("question", "Could you clarify?"),
            action="clarify",
        )

    if action == "chat":
        return respond(
            response=llm_output.get("response", "I'm not sure how to respond."),
            action="chat",
        )

    # ── 5. action == "command" — run through safety filter ────────────
    command = llm_output.get("command", "").strip()
    explanation = llm_output.get("explanation", "")

    if not command:
        return respond(
            action="chat",
            response="The model did not produce a command. Please rephrase.",
        )

    safety_result: SafetyResult = _safety.evaluate(command)

    # ── 6. Unsafe → refuse ────────────────────────────────────────────
    if not safety_result.safe:
        return respond(
            action="refuse",
            response=safety_result.reason,
            command=command,
            explanation=explanation,
        )

    # ── 7. Safe but requires confirmation → hold ──────────────────────
    if safety_result.requires_confirmation:
        _store_pending(session_id, command, explanation, query)
        return respond(
            action="command",
            response=f"This command requires your confirmation. "
                     f"Call /confirm with session_id={session_id} to proceed.",
            command=command,
            explanation=explanation,
            requires_confirmation=True,
        )

    # ── 8. Safe, no confirmation → execute ────────────────────────────
    exec_result = _execute_command(command)
    # Learn from successful commands
    _recipes.add(query, command, exec_result["returncode"], DISTRO)
    return respond(
        action="command",
        response=f"Command executed (exit code {exec_result['returncode']}).",
        command=command,
        explanation=explanation,
        executed=exec_result,
    )


@app.get("/", response_class=HTMLResponse)
async def web_ui():
    """Serve the web dashboard."""
    html_path = os.path.join(os.path.dirname(__file__), "index.html")
    if os.path.isfile(html_path):
        return HTMLResponse(open(html_path).read())
    return HTMLResponse("<h1>GurtAi</h1><p>Web UI not found. Run from the gurtai/ directory.</p>")


@app.get("/sessions")
async def list_sessions():
    """List all conversation sessions, newest first."""
    return {"sessions": _store.list_sessions()}


@app.get("/session/{session_id}")
async def get_session(session_id: str):
    """Get the full conversation history for a session."""
    turns = _store.load(session_id)
    if not turns:
        raise HTTPException(404, f"Session {session_id} not found")
    return {"session_id": session_id, "turns": turns}


@app.delete("/session/{session_id}")
async def delete_session(session_id: str):
    """Delete a conversation session."""
    ok = _store.delete(session_id)
    if not ok:
        raise HTTPException(404, f"Session {session_id} not found")
    return {"deleted": session_id}


@app.post("/confirm", response_model=ConfirmResponse)
async def confirm(req: ConfirmRequest):
    """Confirm or cancel a previously held command."""
    entry = _retrieve_pending(req.session_id)

    if entry is None:
        raise HTTPException(
            status_code=404,
            detail=f"No pending confirmation for session_id={req.session_id}",
        )

    if not req.confirm:
        return ConfirmResponse(
            command=entry["command"],
            error="Cancelled by user",
        )

    # Re-evaluate safety (in case the environment changed)
    safety_result = _safety.evaluate(entry["command"])
    if not safety_result.safe:
        return ConfirmResponse(
            command=entry["command"],
            error=f"Command is no longer safe: {safety_result.reason}",
        )

    exec_result = _execute_command(entry["command"])
    # Learn from confirmed commands too
    _recipes.add(entry["query"], entry["command"], exec_result["returncode"], DISTRO)
    return ConfirmResponse(
        executed=exec_result,
        command=entry["command"],
    )


# ── Learning endpoints ─────────────────────────────────────────────────


class TeachRequest(BaseModel):
    key: str = Field(..., min_length=1, max_length=100)
    value: str = Field(..., min_length=1, max_length=500)


class FeedbackRequest(BaseModel):
    session_id: str = Field(..., min_length=1)
    rating: int = Field(..., ge=1, le=5)
    correction: str = ""


@app.post("/teach")
async def teach(req: TeachRequest):
    """Teach GurtAi a permanent fact.

    Example: {"key": "user_name", "value": "Gurt"}
    GurtAi will remember this across all sessions.
    """
    _knowledge.set(req.key, req.value)
    return {"learned": {req.key: req.value}, "total_facts": len(_knowledge.all())}


@app.post("/forget")
async def forget(req: TeachRequest):
    """Delete a fact GurtAi has learned."""
    ok = _knowledge.delete(req.key)
    if not ok:
        raise HTTPException(404, f"Fact '{req.key}' not found")
    return {"forgotten": req.key}


@app.get("/knowledge")
async def knowledge():
    """View everything GurtAi has learned."""
    return {
        "facts": _knowledge.all(),
        "recipes": _recipes.all(),
        "feedback": _feedback.get_stats(),
    }


@app.post("/feedback")
async def feedback(req: FeedbackRequest):
    """Rate GurtAi's response.

    rating: 1-5 (5 = perfect, 1 = terrible)
    correction: optional text describing what GurtAi should have done

    This data is saved for future fine-tuning.
    """
    # Find the user query and assistant response from the session
    turns = _store.load(req.session_id)
    query = ""
    response = {}
    for t in reversed(turns):
        if t["role"] == "user" and not query:
            query = t["content"] if isinstance(t["content"], str) else ""
        if t["role"] == "assistant" and not response:
            response = t["content"] if isinstance(t["content"], dict) else {}

    _feedback.record(req.session_id, query, response, req.rating, req.correction)

    # If a correction was given, try to learn from it
    if req.correction.strip():
        _knowledge.learn_from_correction(req.correction, "")

    stats = _feedback.get_stats()
    return {
        "recorded": True,
        "rating": req.rating,
        "total_feedback": stats["total"],
        "message": "Thanks for the feedback! GurtAi uses this to improve.",
    }


@app.get("/train")
async def export_training_data():
    """Export rated interactions for model fine-tuning.

    Returns all feedback with rating >= 4 as training examples.
    """
    data = _feedback.export(min_rating=4)
    return {
        "total_examples": len(data),
        "format": "Each entry has: query, response, correction",
        "examples": data,
    }
