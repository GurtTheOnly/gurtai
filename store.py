"""
store.py — Session memory for GurtAi

Stores conversation history as JSON files in ~/.gurtai/sessions/.
No database needed — just flat files.
"""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any


class SessionStore:
    """Persists conversation turns per session_id.

    Each session is a JSON file with an array of turns:
      [
        {"role": "user", "content": "install firefox", "ts": 1715000000},
        {"role": "assistant", "content": {...}, "ts": 1715000001}
      ]
    """

    def __init__(self, data_dir: str | None = None):
        if data_dir is None:
            data_dir = str(Path.home() / ".gurtai" / "sessions")
        self.dir = Path(data_dir).expanduser()
        self.dir.mkdir(parents=True, exist_ok=True)

    # ── CRUD ───────────────────────────────────────────────────────────

    def load(self, session_id: str) -> list[dict[str, Any]]:
        path = self._path(session_id)
        if path.exists():
            return json.loads(path.read_text())
        return []

    def save(self, session_id: str, turns: list[dict[str, Any]]) -> None:
        self._path(session_id).write_text(json.dumps(turns, indent=2, default=str))

    def append(self, session_id: str, role: str, content: Any) -> None:
        turns = self.load(session_id)
        turns.append({
            "role": role,
            "content": content,
            "ts": time.time(),
        })
        self.save(session_id, turns)

    def recent(self, session_id: str, n: int = 6) -> list[dict[str, Any]]:
        """Return the last *n* turns for context injection."""
        return self.load(session_id)[-n:]

    def list_sessions(self) -> list[dict[str, Any]]:
        """Return metadata for all sessions, newest first."""
        sessions = []
        for path in sorted(self.dir.glob("*.json"), reverse=True):
            sid = path.stem
            turns = json.loads(path.read_text())
            sessions.append({
                "session_id": sid,
                "turns": len(turns),
                "created": turns[0]["ts"] if turns else 0,
                "updated": turns[-1]["ts"] if turns else 0,
                "preview": self._preview(turns),
            })
        return sessions

    def delete(self, session_id: str) -> bool:
        path = self._path(session_id)
        if path.exists():
            path.unlink()
            return True
        return False

    # ── Helpers ────────────────────────────────────────────────────────

    def _path(self, session_id: str) -> Path:
        return self.dir / f"{session_id}.json"

    @staticmethod
    def _preview(turns: list[dict]) -> str:
        for t in reversed(turns):
            if t.get("role") == "user":
                content = t.get("content", "")
                if isinstance(content, str) and content.strip():
                    return content[:120]
        return ""

    @staticmethod
    def format_history(turns: list[dict[str, Any]], max_turns: int = 6) -> str:
        """Format recent turns as text for LLM context injection."""
        selected = turns[-max_turns:] if len(turns) > max_turns else turns
        lines = []
        for t in selected:
            role = "User" if t["role"] == "user" else "Assistant"
            content = t["content"]
            if isinstance(content, dict):
                content = json.dumps(content)
            lines.append(f"{role}: {content}")
        return "\n".join(lines)


# Module-level singleton
_store = SessionStore()


def get_store() -> SessionStore:
    return _store
