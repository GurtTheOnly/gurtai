#!/usr/bin/env python3
"""GurtAi CLI — fullscreen TUI with opencode-style branding and learning budget."""

from __future__ import annotations

import os, sys, json, time, signal, subprocess, re, shutil, select, termios, tty, socket
from typing import Any
try:
    import requests
except ImportError:
    print("ERROR: requests not installed. Run: pip install requests")
    sys.exit(1)

SERVER = "http://localhost:1080"
BUDGET_FILE = os.path.expanduser("~/.local/share/learning-budget/state.json")

ANSI_RE = re.compile(r"\033\[[0-9;]*[a-zA-Z]")
R = "\033[0m"
B = "\033[1m"
I = "\033[3m"
H = "\033[?25l"
S = "\033[?25h"
TITLE = "\033]0;GurtAi\007"
CLEAR_FULL = "\033[2J\033[H"

def fg(h):
    r, g, b = int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)
    return f"\033[38;2;{r};{g};{b}m"

PRIMARY = fg("#fab283")
TEXT = fg("#eeeeee")
MUTED = fg("#808080")
BLUE = fg("#5c9cf5")
GREEN = fg("#7fd88f")
RED = fg("#e06c75")
YELLOW = fg("#e5c07b")
CYAN = fg("#56b6c2")
ACCENT = fg("#9d7cd8")
BORDER = fg("#484848")
INFO = CYAN
DARK_RED = fg("#993333")


messages: list[dict] = []
input_text = ""
cursor_pos = 0
pending_sid: str | None = None
session_id: str | None = None
status_text = f"{MUTED}idle{R}"
budget_state: dict | None = None
last_draw = 0.0
running = True
server_proc: subprocess.Popen | None = None
tor_enabled = False

def read_budget() -> dict | None:
    try:
        with open(BUDGET_FILE) as f:
            d = json.load(f)
        total = d.get("budget_seconds", 10800)
        used = d.get("used_seconds", 0)
        return {
            "remaining": max(0, total - used),
            "data_in": d.get("data_bytes_in", 0),
            "data_out": d.get("data_bytes_out", 0),
            "session_active": bool(d.get("session_start")),
        }
    except Exception:
        return None

def fmt_time(s: float) -> str:
    h = int(s // 3600)
    m = int((s % 3600) // 60)
    sec = int(s % 60)
    return f"{h:02d}:{m:02d}:{sec:02d}"

def start_server():
    global server_proc
    try:
        if requests.get(f"{SERVER}/health", timeout=2).status_code == 200:
            return
    except Exception:
        pass
    # Kill stale uvicorn on our port to force a fresh start
    subprocess.run(["pkill", "-f", "uvicorn server:app"], capture_output=True, timeout=3)
    time.sleep(1)
    d = os.path.dirname(os.path.realpath(__file__))
    venv = os.path.join(d, "venv")
    uvicorn = os.path.join(venv, "bin", "uvicorn") if os.path.isdir(venv) else "uvicorn"
    log = os.path.join(d, "server.log")
    with open(log, "a") as lf:
        server_proc = subprocess.Popen(
            [uvicorn, "server:app", "--host", "0.0.0.0", "--port", "1080", "--log-level", "warning"],
            cwd=d, stdout=lf, stderr=lf,
        )
    for _ in range(20):
        if server_proc.poll() is not None:
            break
        try:
            if requests.get(f"{SERVER}/health", timeout=1).status_code == 200:
                return
        except Exception:
            pass
        time.sleep(1)

def ts():
    t = shutil.get_terminal_size((80, 24))
    return t.columns, t.lines

def vis(s):
    return len(ANSI_RE.sub("", s))

def render_md(text):
    text = re.sub(r'\*\*(.+?)\*\*', lambda m: f'{B}{m.group(1)}{R}', text)
    text = re.sub(r'(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)', lambda m: f'{I}{m.group(1)}{R}', text)
    return text

def rpc(e: str, d: dict | None = None) -> dict:
    r = requests.post(f"{SERVER}{e}", json=d, timeout=120) if d else requests.get(f"{SERVER}{e}", timeout=10)
    r.raise_for_status()
    return r.json()

def _wrap(text: str, width: int) -> list[str]:
    if not text:
        return [""]
    width = max(width, 1)
    lines: list[str] = []
    for para in text.split("\n"):
        if not para:
            lines.append("")
            continue
        while para:
            if len(para) <= width:
                lines.append(para)
                break
            sp = para.rfind(" ", 0, width + 1)
            if sp <= 0:
                lines.append(para[:width])
                para = para[width:]
            else:
                lines.append(para[:sp])
                para = para[sp:].lstrip()
            if len(lines) > 200:
                lines.append(para)
                break
    return lines

def draw():
    global last_draw, budget_state
    budget_state = read_budget()
    cols, rows = ts()

    content_w = int(cols * 0.75)
    content_w = max(min(content_w, cols - 8), 64)
    pad = (cols - content_w) // 2
    cw = content_w - 6

    timer_str = ""
    if budget_state is not None:
        if budget_state["remaining"] > 0:
            timer_str = f"{INFO}\u23f1{R} {MUTED}{fmt_time(budget_state['remaining'])}{R}"
        else:
            timer_str = f"{RED}\u23f0{R} {RED}{fmt_time(0)}{R}"

    tor_str = ""
    if tor_enabled:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(1)
            s.connect(("127.0.0.1", 9050))
            tor_str = f"{GREEN}\u25c9{R} {MUTED}Tor{R}"
            s.close()
        except Exception:
            tor_str = f"{RED}\u25c9{R} {MUTED}Tor{R}"

    status_clean = ANSI_RE.sub("", status_text)
    mode_str = f"{MUTED}{status_clean}{R}"

    hdr_right = "  ".join(filter(None, [timer_str, tor_str]))
    hdr_fill = content_w - 8 - vis(hdr_right) if hdr_right else 0
    header = f"{' ' * pad}  {MUTED}GurtAi{R}{' ' * max(0, hdr_fill)}{hdr_right}"

    sep = f"{' ' * pad}{BORDER}{'─' * content_w}{R}"

    msg_slots = rows - 4
    visible = messages[-msg_slots:] if len(messages) > msg_slots else messages

    last_user = -1
    for i, msg in enumerate(visible):
        if msg.get("role") == "user":
            last_user = i

    body = []
    inner_w = content_w - 4
    for midx, msg in enumerate(visible):
        role = msg.get("role", "")
        text = msg.get("text", "")
        extra = msg.get("extra", "")
        rail = PRIMARY if role == "user" else (DARK_RED if role == "assistant" else MUTED)
        rendered = render_md(text)
        wrapped = _wrap(rendered, cw - 6)

        if role == "user":
            body.append(f"{' ' * pad}  {BORDER}\u250c{'\u2500' * inner_w}\u2510{R}")
            for w in wrapped:
                if not w.strip():
                    s = inner_w
                    body.append(f"{' ' * pad}  {BORDER}\u2502{R}{' ' * s}{BORDER}\u2502{R}")
                    continue
                p = inner_w - 2 - vis(w)
                if p < 0: p = 0
                body.append(f"{' ' * pad}  {BORDER}\u2502{R}  {w}{' ' * p}{BORDER}\u2502{R}")
            if extra:
                for w in _wrap(extra, cw - 6):
                    p = inner_w - 2 - vis(w)
                    if p < 0: p = 0
                    body.append(f"{' ' * pad}  {BORDER}\u2502{R}  {MUTED}{w}{R}{' ' * p}{BORDER}\u2502{R}")
            if midx == last_user:
                t = f"  {MUTED}{I}Gurt is always here for you{R}"
                p = inner_w - vis(t)
                if p < 0: p = 0
                body.append(f"{' ' * pad}  {BORDER}\u2502{R}{t}{' ' * p}{BORDER}\u2502{R}")
            body.append(f"{' ' * pad}  {BORDER}\u2514{'\u2500' * inner_w}\u2518{R}")
        else:
            first_para = True
            for w in wrapped:
                if not w.strip():
                    body.append(f"{' ' * pad}  {rail}\u2502{R}  ")
                    first_para = True
                    continue
                rl = rail + ("\u2502" if first_para else " ")
                first_para = False
                body.append(f"{' ' * pad}  {rl}{R}  {w}")
            if extra:
                for w in _wrap(extra, cw - 6):
                    body.append(f"{' ' * pad}  {MUTED}\u2502{R}  {MUTED}{w}{R}")

        if midx < len(visible) - 1:
            body.append("")

    if len(body) > msg_slots:
        body = body[-msg_slots:]
    while len(body) < msg_slots:
        body.append("")

    mi = cw - 4
    d = input_text[-mi:] if len(input_text) > mi else input_text
    inp = f"{' ' * pad}  {MUTED}\u276f{R} {d}"

    ft_right = f"{'  '.join(filter(None, [mode_str]))}"
    remaining = pad + content_w - vis(inp) - vis(ft_right)
    ft_fill = max(0, remaining)
    footer = f"{inp}{' ' * ft_fill}{ft_right}"

    sys.stdout.write(TITLE + CLEAR_FULL + H + "\n".join([header, sep, "", *body, footer]))
    sys.stdout.flush()
    last_draw = time.time()

def getch(timeout: float = 1.0) -> str | None:
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        r, _, _ = select.select([fd], [], [], timeout)
        if r:
            ch = sys.stdin.read(1)
            if ch == "\x1b":
                rest = sys.stdin.read(2)
                return ch + rest
            return ch
        return None
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)

def add_msg(role: str, text: str, extra: str = "") -> None:
    messages.append({"role": role, "text": text, "extra": extra})

def set_status(s: str) -> None:
    global status_text
    status_text = s
    draw()

def main():
    global input_text, cursor_pos, pending_sid, session_id, running

    signal.signal(signal.SIGWINCH, lambda *_: None)
    start_server()
    add_msg("assistant", "hey your little Gurtie well help you!")
    draw()

    while running:
        ch = getch(1.0)

        if ch is None:
            if time.time() - last_draw >= 1.0:
                budget_state = read_budget()
            continue

        if ch in ("\x03", "\x04"):
            break

        if ch == "\x14":  # Ctrl+T — toggle Tor
            global tor_enabled
            tor_enabled = not tor_enabled
            draw()
            continue

        if ch in ("\r", "\n"):
            line = input_text.strip()
            input_text = ""
            cursor_pos = 0
            draw()
            if not line:
                continue
            if line in ("/exit", "/quit"):
                break
            if line == "/help":
                add_msg("system", "/teach <k> <v>\n/knowledge\n/confirm\n/cancel\n/status\n/exit\n/think <q>\n/review\nCtrl+T toggle Tor")
                draw()
                continue
            if line.startswith("/teach "):
                p = line[7:].split(" ", 1)
                if len(p) == 2:
                    try:
                        rpc("/teach", {"key": p[0], "value": p[1]})
                        add_msg("assistant", f"Got it! Remembering: {p[0]} = {p[1]}")
                    except Exception as e:
                        add_msg("assistant", f"Oops: {e}")
                else:
                    add_msg("assistant", "Usage: /teach <key> <value>")
                draw()
                continue
            if line == "/knowledge":
                try:
                    r = rpc("/knowledge")
                    f = r.get("facts", {})
                    if f:
                        add_msg("assistant", "\n".join(f"  {k}: {v}" for k, v in f.items()))
                    else:
                        add_msg("assistant", "Nothing learned yet. Try /teach!")
                except Exception as e:
                    add_msg("assistant", f"Oops: {e}")
                draw()
                continue
            if line == "/status":
                try:
                    h = rpc("/health")
                    c = rpc("/config")
                    m = "loaded" if h.get("model_loaded") else "not loaded"
                    add_msg("system", f"Model: {m}\nDistro: {c.get('distro','?')}\nPkg: {c.get('pkg_manager','?')}")
                except Exception:
                    add_msg("assistant", "Can't reach server.")
                draw()
                continue
            if line == "/confirm":
                if pending_sid:
                    try:
                        rp = rpc("/confirm", {"session_id": pending_sid, "confirm": True})
                        ex = rp.get("executed")
                        if ex:
                            add_msg("assistant", f"Confirmed \u2192 exit {ex.get('returncode', -1)}", ex.get("stdout", ""))
                        pending_sid = None
                    except Exception as e:
                        add_msg("assistant", f"Error: {e}")
                else:
                    add_msg("assistant", "Nothing to confirm.")
                draw()
                continue
            if line == "/cancel":
                if pending_sid:
                    try:
                        rpc("/confirm", {"session_id": pending_sid, "confirm": False})
                        add_msg("assistant", "Cancelled.")
                        pending_sid = None
                    except Exception as e:
                        add_msg("assistant", f"Error: {e}")
                else:
                    add_msg("assistant", "Nothing to cancel.")
                draw()
                continue

            if line.startswith("/think "):
                query = line[7:]
                add_msg("user", f"think: {query}")
                set_status(f"{YELLOW}generating{R}")
                try:
                    d: dict[str, Any] = {"query": f"Think step by step before answering.\n\n{query}"}
                    if session_id: d["session_id"] = session_id
                    if pending_sid: d["session_id"] = pending_sid
                    d["use_tor"] = tor_enabled
                    rp = rpc("/ask", d)
                    session_id = rp.get("session_id", session_id)
                    t = rp.get("response", "") or rp.get("explanation", "")
                    add_msg("assistant", t)
                    set_status(f"{MUTED}idle{R}")
                except requests.exceptions.ConnectionError:
                    add_msg("assistant", "Can't reach the server.")
                    set_status(f"{RED}offline{R}")
                except Exception as e:
                    add_msg("assistant", f"Something: {e}")
                    set_status(f"{RED}error{R}")
                draw()
                continue

            if line == "/review":
                if not pending_sid:
                    add_msg("assistant", "No pending command to review.")
                    draw()
                    continue
                try:
                    entry = rpc(f"/session/{pending_sid}")
                    turns = entry.get("turns", [])
                    last_cmd = ""
                    for t in reversed(turns):
                        if isinstance(t.get("content"), dict) and t["content"].get("command"):
                            last_cmd = t["content"]["command"]
                            break
                    if not last_cmd:
                        add_msg("assistant", "Could not find pending command.")
                        draw()
                        continue
                    add_msg("user", f"review: {last_cmd[:60]}")
                    set_status(f"{YELLOW}reviewing{R}")
                    d = {"query": f"Review this command for safety, impact, and potential issues. List risks:\n\n{last_cmd}"}
                    if session_id: d["session_id"] = session_id
                    if pending_sid: d["session_id"] = pending_sid
                    d["use_tor"] = tor_enabled
                    rp = rpc("/ask", d)
                    session_id = rp.get("session_id", session_id)
                    t = rp.get("response", "") or rp.get("explanation", "")
                    add_msg("assistant", t)
                    set_status(f"{MUTED}idle{R}")
                except Exception as e:
                    add_msg("assistant", f"Review error: {e}")
                    set_status(f"{RED}error{R}")
                draw()
                continue

            add_msg("user", line)
            set_status(f"{YELLOW}generating{R}")
            try:
                d: dict[str, Any] = {"query": line}
                if session_id:
                    d["session_id"] = session_id
                if pending_sid:
                    d["session_id"] = pending_sid
                d["use_tor"] = tor_enabled
                rp = rpc("/ask", d)
                session_id = rp.get("session_id", session_id)
                if rp.get("requires_confirmation"):
                    pending_sid = rp.get("session_id", pending_sid)
                a = rp.get("action", "chat")
                t = rp.get("response", "") or rp.get("explanation", "")
                if a == "command":
                    cmd = rp.get("command", "")
                    ex = rp.get("executed")
                    if rp.get("requires_confirmation"):
                        add_msg("assistant", f"Needs OK:\n  {cmd}", "Type /confirm or /cancel")
                    elif ex:
                        o = ex.get("stdout", "")[:500]
                        e = ex.get("stderr", "")[:500]
                        x = ""
                        if o:
                            x += f"\n{o}"
                        if e:
                            x += f"\n{e}"
                        add_msg("assistant", f"`{cmd}` \u2192 exit {ex.get('returncode', -1)}", x.strip() if x.strip() else "")
                    else:
                        add_msg("assistant", f"{t}\n  {cmd}")
                    set_status(f"{GREEN}command{R}")
                elif a == "refuse":
                    add_msg("assistant", f"{RED}{t}{R}")
                    set_status(f"{RED}refused{R}")
                elif a == "clarify":
                    add_msg("assistant", t)
                    set_status(f"{MUTED}idle{R}")
                else:
                    add_msg("assistant", t)
                    set_status(f"{MUTED}idle{R}")
            except requests.exceptions.ConnectionError:
                add_msg("assistant", "Can't reach the server.")
                set_status(f"{RED}offline{R}")
            except Exception as e:
                add_msg("assistant", f"Something: {e}")
                set_status(f"{RED}error{R}")

        elif ch == "\x7f":
            if cursor_pos > 0:
                input_text = input_text[:cursor_pos - 1] + input_text[cursor_pos:]
                cursor_pos -= 1
                draw()
        elif ch == "\x1b[D":
            if cursor_pos > 0:
                cursor_pos -= 1
                draw()
        elif ch == "\x1b[C":
            if cursor_pos < len(input_text):
                cursor_pos += 1
                draw()
        elif ch in ("\x1b[A", "\x1b[B"):
            pass
        elif len(ch) == 1 and ch.isprintable():
            input_text = input_text[:cursor_pos] + ch + input_text[cursor_pos:]
            cursor_pos += 1
            draw()

    sys.stdout.write(f"{S}\n")
    sys.stdout.flush()
    if server_proc:
        server_proc.terminate()

if __name__ == "__main__":
    main()
