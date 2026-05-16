#!/usr/bin/env python3
"""
chat.py — TUI chat interface for GurtAi

Usage:
    python chat.py                          # connect to localhost:8080
    python chat.py --server=http://10.0.0.5:8080

Controls:
    /help          — show commands
    /confirm       — approve held command
    /cancel        — reject held command
    /status        — show budget + server info
    Ctrl+C / /exit — quit
"""

from __future__ import annotations

import os
import sys
import json
import readline
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

try:
    import requests
except ImportError:
    print("ERROR: requests not installed. Run: pip install requests")
    sys.exit(1)

HISTFILE = Path.home() / ".gurtai_history"
SERVER = "http://localhost:8080"

# ── ANSI colors ──────────────────────────────────────────────────────────────

class C:
    bold = "\033[1m"
    dim = "\033[2m"
    reset = "\033[0m"
    black = "\033[30m"
    red = "\033[31m"
    green = "\033[32m"
    yellow = "\033[33m"
    blue = "\033[34m"
    magenta = "\033[35m"
    cyan = "\033[36m"
    white = "\033[37m"
    bg_black = "\033[40m"
    bg_red = "\033[41m"
    bg_green = "\033[42m"
    bg_yellow = "\033[43m"
    bg_blue = "\033[44m"
    bg_magenta = "\033[45m"
    bg_cyan = "\033[46m"
    bg_grey = "\033[48;5;236m"
    grey = "\033[38;5;245m"
    orange = "\033[38;5;214m"


LOGO = f"""{C.bg_grey}{C.bold}{C.cyan}╭─{C.reset}{C.bg_grey} {C.bold}{C.magenta}Gurt{C.reset}{C.bg_grey}{C.cyan}Ai{C.reset}{C.bg_grey} {C.cyan}─╮{C.reset}"""


def server_url() -> str:
    for arg in sys.argv:
        if arg.startswith("--server="):
            return arg.split("=", 1)[1].rstrip("/")
    return os.environ.get("GURTAI_URL", SERVER)


def rpc(endpoint: str, data: dict | None = None) -> dict[str, Any]:
    url = f"{server_url()}{endpoint}"
    if data:
        r = requests.post(url, json=data, timeout=60)
    else:
        r = requests.get(url, timeout=10)
    r.raise_for_status()
    return r.json()


def print_banner():
    ts = shutil.get_terminal_size((80, 24))
    width = ts.columns

    try:
        health = rpc("/health")
        cfg = rpc("/config")
        model_status = f"{C.green}✓{C.reset} model loaded" if health.get("model_loaded") else f"{C.yellow}✗{C.reset} safety-only mode"
        distro = cfg.get("distro", "?")
        pkg = cfg.get("pkg_manager", "?")
    except Exception:
        model_status = f"{C.red}✗{C.reset} server unreachable"
        distro = "?"
        pkg = "?"

    print()
    print(f"{LOGO}")
    print(f"  {C.grey}Local Linux AI Agent{C.reset}")
    print(f"  {C.grey}{distro} › {pkg}{C.reset}")
    print(f"  {model_status}")
    print(f"  {C.grey}{server_url()}{C.reset}")
    print()


def print_msg(role: str, text: str, color: str, extra: str = ""):
    label = f"{color}{C.bold}{role}{C.reset}"
    ts = datetime.now().strftime("%H:%M")
    lines = text.strip().split("\n")
    for line in lines:
        print(f"  {label} {line}")
    if extra:
        print(f"  {C.grey}{extra}{C.reset}")


def short_feedback(session_id: str, rating: int, correction: str = ""):
    """Send feedback without prompting."""
    try:
        rpc("/feedback", {"session_id": session_id, "rating": rating, "correction": correction})
    except Exception:
        pass


def handle_response(resp: dict[str, Any]):
    action = resp.get("action", "chat")

    if action == "chat":
        text = resp.get("response", "") or resp.get("explanation", "")
        print_msg("GurtAi", text, C.cyan)

    elif action == "refuse":
        print_msg("GurtAi", resp.get("response", "Request refused."), C.red)

    elif action == "clarify":
        print_msg("GurtAi", resp.get("response", "Could you clarify?"), C.yellow)

    elif action == "command":
        cmd = resp.get("command", "")
        expl = resp.get("explanation", "")
        exec_result = resp.get("executed")
        requires_conf = resp.get("requires_confirmation", False)
        sid = resp.get("session_id", "")

        if requires_conf:
            print_msg("GurtAi", f"Command needs confirmation:", C.yellow)
            print(f"    {C.bold}{cmd}{C.reset}")
            print(f"    {C.grey}Use /confirm to approve or /cancel to reject{C.reset}")
            if sid:
                print(f"    {C.grey}session: {sid}{C.reset}")
        elif exec_result:
            rc = exec_result.get("returncode", -1)
            out = exec_result.get("stdout", "")
            err = exec_result.get("stderr", "")
            ok = rc == 0
            print_msg("GurtAi", f"`{cmd}` → exit {rc}", C.green if ok else C.red)
            if out:
                for line in out.split("\n"):
                    print(f"    {C.grey}{line}{C.reset}")
            if err:
                for line in err.split("\n"):
                    print(f"    {C.red}{line}{C.reset}")
        else:
            print_msg("GurtAi", f"{expl}", C.green)
            print(f"    {C.bold}{cmd}{C.reset}")


def handle_confirm():
    try:
        resp = rpc("/ask", {"query": ""})
        print_msg("System", "No pending confirmation.", C.grey)
    except Exception:
        pass


def main():
    global SERVER
    SERVER = server_url()

    # Try loading model
    if HISTFILE.exists():
        readline.read_history_file(str(HISTFILE))
    readline.set_history_length(500)

    print_banner()
    print(f"  {C.grey}Type /help for commands · Ctrl+C to quit{C.reset}\n")

    pending_sid: str | None = None

    while True:
        try:
            line = input(f"  {C.magenta}❯{C.reset} ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if not line:
            continue

        readline.add_history(line)

        if line == "/exit" or line == "/quit":
            break

        if line == "/help":
            print(f"  {C.grey}/teach <k> <v> — teach GurtAi a fact (e.g. /teach user_name Gurt){C.reset}")
            print(f"  {C.grey}/knowledge     — see what GurtAi has learned{C.reset}")
            print(f"  {C.grey}/confirm       — approve held command{C.reset}")
            print(f"  {C.grey}/cancel        — reject held command{C.reset}")
            print(f"  {C.grey}/status        — server health + budget{C.reset}")
            print(f"  {C.grey}/exit          — quit{C.reset}")
            continue

        if line.startswith("/teach "):
            parts = line[len("/teach "):].split(" ", 1)
            if len(parts) == 2:
                try:
                    r = rpc("/teach", {"key": parts[0], "value": parts[1]})
                    print(f"  {C.green}Learned: {parts[0]} = {parts[1]}{C.reset}")
                except Exception as e:
                    print(f"  {C.red}{e}{C.reset}")
            else:
                print(f"  {C.yellow}Usage: /teach <key> <value>{C.reset}")
            continue

        if line == "/knowledge":
            try:
                r = rpc("/knowledge")
                facts = r.get("facts", {})
                recipes = r.get("recipes", [])
                stats = r.get("feedback", {})
                if facts:
                    print(f"  {C.cyan}Things I know:{C.reset}")
                    for k, v in facts.items():
                        print(f"    {C.grey}{k}:{C.reset} {v}")
                if recipes:
                    print(f"  {C.cyan}Recipes learned:{C.reset}")
                    for rec in recipes[-5:]:
                        print(f"    {C.grey}\"{rec['query']}\" →{C.reset} {rec['command']}")
                print(f"  {C.grey}Feedback: {stats.get('total', 0)} total, {stats.get('positive', 0)} positive{C.reset}")
            except Exception as e:
                print(f"  {C.red}{e}{C.reset}")
            continue

        if line == "/status":
            try:
                health = rpc("/health")
                cfg = rpc("/config")
                model = f"{C.green}loaded{C.reset}" if health.get("model_loaded") else f"{C.yellow}not loaded{C.reset}"
                print(f"  {C.grey}server:  {server_url()}{C.reset}")
                print(f"  {C.grey}model:   {model}{C.reset}")
                print(f"  {C.grey}distro:  {cfg.get('distro', '?')}{C.reset}")
                print(f"  {C.grey}pkg:     {cfg.get('pkg_manager', '?')}{C.reset}")
                print(f"  {C.grey}pending: {health.get('pending_confirmations', 0)}{C.reset}")
            except Exception as e:
                print(f"  {C.red}error: {e}{C.reset}")
            continue

        if line == "/confirm":
            if pending_sid:
                try:
                    resp = rpc("/confirm", {"session_id": pending_sid, "confirm": True})
                    exec_result = resp.get("executed")
                    if exec_result:
                        rc = exec_result.get("returncode", -1)
                        ok = rc == 0
                        print_msg("GurtAi", f"Confirmed → exit {rc}", C.green if ok else C.red)
                        out = exec_result.get("stdout", "")
                        err = exec_result.get("stderr", "")
                        if out:
                            for l in out.split("\n"):
                                print(f"    {C.grey}{l}{C.reset}")
                        if err:
                            for l in err.split("\n"):
                                print(f"    {C.red}{l}{C.reset}")
                    pending_sid = None
                except Exception as e:
                    print(f"  {C.red}error: {e}{C.reset}")
            else:
                print(f"  {C.grey}No pending command.{C.reset}")
            continue

        if line == "/cancel":
            if pending_sid:
                try:
                    rpc("/confirm", {"session_id": pending_sid, "confirm": False})
                    print(f"  {C.yellow}Cancelled.{C.reset}")
                    pending_sid = None
                except Exception as e:
                    print(f"  {C.red}error: {e}{C.reset}")
            else:
                print(f"  {C.grey}No pending command.{C.reset}")
            continue

        # ── Send query ────────────────────────────────────────────────
        try:
            data = {"query": line}
            if pending_sid:
                data["session_id"] = pending_sid
            resp = rpc("/ask", data)

            # Track pending session
            if resp.get("requires_confirmation"):
                pending_sid = resp.get("session_id", pending_sid)

            handle_response(resp)

        except requests.exceptions.ConnectionError:
            print(f"  {C.red}Cannot connect to {server_url()}{C.reset}")
            print(f"  {C.grey}Is the server running?{C.reset}")
        except Exception as e:
            print(f"  {C.red}error: {e}{C.reset}")

    # Save history
    HISTFILE.parent.mkdir(parents=True, exist_ok=True)
    readline.write_history_file(str(HISTFILE))
    print(f"  {C.grey}bye{C.reset}")


if __name__ == "__main__":
    main()
