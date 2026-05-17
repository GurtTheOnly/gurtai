"""Provider router — picks the best free AI for each query."""

from __future__ import annotations

import socket as _socket

from . import llm7

SYSTEM_CMDS = {
    "install", "remove", "delete", "edit", "run", "execute",
    "scan", "fix", "update", "upgrade", "restart", "stop",
    "start", "enable", "disable", "reboot", "shutdown",
    "status",
}


def classify(query: str) -> str:
    q = query.lower().strip()
    if q.startswith("/"):
        return "system"
    if any(q.startswith(c) for c in SYSTEM_CMDS):
        return "command"
    return "chat"


def ask(query: str, history: str = "", use_tor: bool = False) -> str:
    try:
        return llm7.ask(query, history=history, use_tor=use_tor)
    except Exception as e:
        raise ConnectionError(str(e))


def check_tor() -> bool:
    s = _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM)
    s.settimeout(2)
    try:
        s.connect(("127.0.0.1", 9050))
        return True
    except Exception:
        return False
    finally:
        s.close()


def socks_available() -> bool:
    try:
        import socks
        return True
    except ImportError:
        return False
