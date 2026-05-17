"""
client.py — Python client for the GurtAi HTTP API.

Provides a typed interface for interacting with a running GurtAi server.

Usage:
    from client import GurtAiClient

    ai = GurtAiClient("http://localhost:1080")
    result = ai.ask("install firefox")
    print(result.command)

    if result.requires_confirmation:
        confirm = ai.confirm(result.session_id)
        print(confirm.executed)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import requests


# ---------------------------------------------------------------------------
# Response types
# ---------------------------------------------------------------------------


@dataclass
class AskResponse:
    action: str = "chat"
    response: str = ""
    command: str | None = None
    explanation: str = ""
    executed: dict[str, Any] | None = None
    requires_confirmation: bool = False
    session_id: str = ""
    error: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AskResponse:
        return cls(
            action=data.get("action", "chat"),
            response=data.get("response", ""),
            command=data.get("command"),
            explanation=data.get("explanation", ""),
            executed=data.get("executed"),
            requires_confirmation=data.get("requires_confirmation", False),
            session_id=data.get("session_id", ""),
            error=data.get("error"),
        )


@dataclass
class ConfirmResponse:
    executed: dict[str, Any] | None = None
    command: str | None = None
    error: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ConfirmResponse:
        return cls(
            executed=data.get("executed"),
            command=data.get("command"),
            error=data.get("error"),
        )


@dataclass
class HealthResponse:
    status: str = ""
    model_loaded: bool = False
    model_path: str | None = None
    pending_confirmations: int = 0

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> HealthResponse:
        return cls(
            status=data.get("status", ""),
            model_loaded=data.get("model_loaded", False),
            model_path=data.get("model_path"),
            pending_confirmations=data.get("pending_confirmations", 0),
        )


@dataclass
class ConfigResponse:
    distro: str = ""
    model_path: str = ""
    n_ctx: int = 4096
    n_threads: int = 4
    max_tokens: int = 512
    command_timeout: int = 30
    llm_enabled: bool = True

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ConfigResponse:
        return cls(
            distro=data.get("distro", ""),
            model_path=data.get("model_path", ""),
            n_ctx=data.get("n_ctx", 4096),
            n_threads=data.get("n_threads", 4),
            max_tokens=data.get("max_tokens", 512),
            command_timeout=data.get("command_timeout", 30),
            llm_enabled=data.get("llm_enabled", True),
        )


@dataclass
class EvalResponse:
    raw: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EvalResponse:
        return cls(raw=data.get("raw", ""))


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------


class GurtAiError(Exception):
    """Raised when the GurtAi server returns a non-OK response."""


class GurtAiClient:
    """Client for the GurtAi HTTP API.

    Args:
        base_url: Server URL, e.g. "http://localhost:1080".
        timeout: Request timeout in seconds.
    """

    def __init__(self, base_url: str = "http://localhost:1080", timeout: int = 60):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def health(self) -> HealthResponse:
        r = requests.get(f"{self.base_url}/health", timeout=self.timeout)
        if r.status_code != 200:
            raise GurtAiError(f"Health check failed: {r.status_code} {r.text}")
        return HealthResponse.from_dict(r.json())

    def config(self) -> ConfigResponse:
        r = requests.get(f"{self.base_url}/config", timeout=self.timeout)
        if r.status_code != 200:
            raise GurtAiError(f"Config request failed: {r.status_code} {r.text}")
        return ConfigResponse.from_dict(r.json())

    def ask(self, query: str, session_id: str | None = None) -> AskResponse:
        r = requests.post(
            f"{self.base_url}/ask",
            json={"query": query, "session_id": session_id},
            timeout=self.timeout,
        )
        if r.status_code != 200:
            raise GurtAiError(f"Ask request failed: {r.status_code} {r.text}")
        return AskResponse.from_dict(r.json())

    def confirm(self, session_id: str, confirm: bool = True) -> ConfirmResponse:
        r = requests.post(
            f"{self.base_url}/confirm",
            json={"session_id": session_id, "confirm": confirm},
            timeout=self.timeout,
        )
        if r.status_code != 200:
            raise GurtAiError(f"Confirm request failed: {r.status_code} {r.text}")
        return ConfirmResponse.from_dict(r.json())

    def eval(self, query: str) -> EvalResponse:
        """Send a query and get the raw LLM output (bypasses JSON parsing).

        Useful for running eval_suite.py against a live server.
        """
        r = requests.post(
            f"{self.base_url}/eval",
            json={"query": query},
            timeout=self.timeout,
        )
        if r.status_code != 200:
            raise GurtAiError(f"Eval request failed: {r.status_code} {r.text}")
        return EvalResponse.from_dict(r.json())
