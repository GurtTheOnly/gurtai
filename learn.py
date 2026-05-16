"""
learn.py — GurtAi Learning System

Gives GurtAi permanent memory and the ability to learn from interactions.

Three stores:
  1. KnowledgeStore  — facts you teach it (permanent, cross-session)
  2. RecipeStore     — successful command sequences it remembers
  3. FeedbackStore   — ratings + corrections for future fine-tuning

Every fact, recipe, and correction gets injected into the LLM prompt context
so GurtAi actually uses what it's learned.
"""

from __future__ import annotations

import json
import time
import re
from pathlib import Path
from typing import Any


# ── Knowledge Store ──────────────────────────────────────────────────────────

class KnowledgeStore:
    """Permanent key-value memory.

    Facts are stored in ~/.gurtai/knowledge.json and injected into every prompt.

    Example facts:
      {"user_name": "Gurt", "preferred_editor": "nvim", "server_ip": "192.168.1.100"}
    """

    def __init__(self, path: str | None = None):
        if path is None:
            path = str(Path.home() / ".gurtai" / "knowledge.json")
        self.path = Path(path).expanduser()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._data: dict[str, Any] = {}
        self._load()

    def _load(self):
        if self.path.exists():
            try:
                self._data = json.loads(self.path.read_text())
            except (json.JSONDecodeError, OSError):
                self._data = {}

    def _save(self):
        self.path.write_text(json.dumps(self._data, indent=2, default=str))

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._data[key] = value
        self._save()

    def delete(self, key: str) -> bool:
        if key in self._data:
            del self._data[key]
            self._save()
            return True
        return False

    def all(self) -> dict[str, Any]:
        return dict(self._data)

    def as_context(self) -> str:
        """Format stored knowledge as text for LLM prompt injection."""
        if not self._data:
            return ""
        lines = ["Things I know about the user/system:"]
        for k, v in self._data.items():
            lines.append(f"  - {k}: {v}")
        return "\n".join(lines)

    def learn_from_correction(self, query: str, correction: str) -> None:
        """Extract a fact from a correction like 'my name is Gurt'."""
        patterns = [
            (r"my name is (\w+)", "user_name"),
            (r"i use (\w+)", "preferred_editor"),
            (r"my (?:favourite|favorite) editor is (\w+)", "preferred_editor"),
            (r"my shell is (\w+)", "shell"),
            (r"i('m| am) on (\w+)", "current_os"),
        ]
        for pattern, key in patterns:
            m = re.search(pattern, query.lower())
            if m:
                self.set(key, m.group(1).strip())


# ── Recipe Store ─────────────────────────────────────────────────────────────

class RecipeStore:
    """Remembers successful command sequences.

    When GurtAi runs a command that exits successfully, the query + command
    pair can be stored as a 'recipe' for future reference.

    Recipes are stored in ~/.gurtai/recipes.json
    """

    def __init__(self, path: str | None = None):
        if path is None:
            path = str(Path.home() / ".gurtai" / "recipes.json")
        self.path = Path(path).expanduser()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._recipes: list[dict[str, Any]] = []
        self._load()

    def _load(self):
        if self.path.exists():
            try:
                self._recipes = json.loads(self.path.read_text())
            except (json.JSONDecodeError, OSError):
                self._recipes = []

    def _save(self):
        self.path.write_text(json.dumps(self._recipes, indent=2, default=str))

    def add(self, query: str, command: str, exit_code: int, distro: str) -> None:
        """Store a successful command execution as a recipe."""
        if exit_code != 0:
            return  # only remember successes
        # Avoid duplicates
        for r in self._recipes:
            if r["command"] == command:
                return
        self._recipes.append({
            "query": query,
            "command": command,
            "distro": distro,
            "ts": time.time(),
            "uses": 1,
        })
        # Keep only last 50
        self._recipes = self._recipes[-50:]
        self._save()

    def find(self, query: str) -> str | None:
        """Find a recipe matching the query."""
        q = query.lower()
        for r in reversed(self._recipes):
            if r["query"].lower() in q or q in r["query"].lower():
                r["uses"] = r.get("uses", 1) + 1
                self._save()
                return r["command"]
        return None

    def all(self) -> list[dict[str, Any]]:
        return list(self._recipes)

    def as_context(self) -> str:
        """Format recent recipes for prompt injection."""
        if not self._recipes:
            return ""
        recent = self._recipes[-5:]
        lines = ["Commands I've successfully run before:"]
        for r in recent:
            lines.append(f"  - \"{r['query']}\" → `{r['command']}`")
        return "\n".join(lines)


# ── Feedback Store ───────────────────────────────────────────────────────────

class FeedbackStore:
    """Stores user ratings and corrections for future fine-tuning.

    Stored in ~/.gurtai/feedback.jsonl — one JSON object per line.
    Easy to process for training later.
    """

    def __init__(self, path: str | None = None):
        if path is None:
            path = str(Path.home() / ".gurtai" / "feedback.jsonl")
        self.path = Path(path).expanduser()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, session_id: str, query: str, response: dict[str, Any],
               rating: int, correction: str = "") -> None:
        """Record feedback for a single interaction."""
        entry = {
            "session_id": session_id,
            "query": query,
            "response": response,
            "rating": rating,
            "correction": correction,
            "ts": time.time(),
        }
        with open(self.path, "a") as f:
            f.write(json.dumps(entry, default=str) + "\n")

    def export(self, min_rating: int = 4) -> list[dict[str, Any]]:
        """Export all feedback with rating >= min_rating for training."""
        if not self.path.exists():
            return []
        entries = []
        with open(self.path) as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        entries.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        return [e for e in entries if e.get("rating", 0) >= min_rating]

    def get_stats(self) -> dict[str, int]:
        """Return aggregate feedback stats."""
        if not self.path.exists():
            return {"total": 0, "positive": 0, "negative": 0, "corrected": 0}
        total = pos = neg = corr = 0
        with open(self.path) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    e = json.loads(line)
                    total += 1
                    if e.get("rating", 0) >= 4:
                        pos += 1
                    elif e.get("rating", 0) <= 2:
                        neg += 1
                    if e.get("correction", "").strip():
                        corr += 1
                except json.JSONDecodeError:
                    continue
        return {"total": total, "positive": pos, "negative": neg, "corrected": corr}


# ── Singleton accessors ──────────────────────────────────────────────────────

_knowledge = KnowledgeStore()
_recipes = RecipeStore()
_feedback = FeedbackStore()


def get_knowledge() -> KnowledgeStore:
    return _knowledge


def get_recipes() -> RecipeStore:
    return _recipes


def get_feedback() -> FeedbackStore:
    return _feedback
