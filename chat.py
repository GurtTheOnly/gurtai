#!/usr/bin/env python3

from __future__ import annotations

import os, sys, shutil, signal, subprocess, re
from typing import Any
try:
    import requests
except ImportError:
    print("ERROR: requests not installed. Run: pip install requests")
    sys.exit(1)

SERVER = "http://localhost:1080"
ANSI_RE = re.compile(r'\033\[[0-9;]*[a-zA-Z]')
R = "\033[0m"
B = "\033[1m"
H = "\033[?25l"
S = "\033[?25h"

def fg(h):
    r, g, b = int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)
    return f"\033[38;2;{r};{g};{b}m"

def bg(h):
    r, g, b = int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)
    return f"\033[48;2;{r};{g};{b}m"

PRIMARY = fg("#fab283")
TEXT = fg("#eeeeee")
MUTED = fg("#808080")
BLUE = fg("#5c9cf5")
GREEN = fg("#7fd88f")
RED = fg("#e06c75")
YELLOW = fg("#e5c07b")
BORDER = fg("#484848")
ELEMENT_FG = fg("#1e1e1e")
PANEL_FG = fg("#141414")

PANEL_BG = bg("#141414")
ELEMENT_BG = bg("#1e1e1e")

messages: list[dict] = []
input_text = ""
cursor_pos = 0
pending_sid: str | None = None
session_id: str | None = None
status_text = f"{MUTED}idle{R}"
device_info: dict = {}

def url() -> str:
    for a in sys.argv:
        if a.startswith("--server="): return a.split("=",1)[1].rstrip("/")
    return os.environ.get("GURTAI_URL", SERVER)

def rpc(e: str, d: dict = None) -> dict:
    r = requests.post(f"{url()}{e}", json=d, timeout=120) if d else requests.get(f"{url()}{e}", timeout=10)
    r.raise_for_status(); return r.json()

def ts(): t = shutil.get_terminal_size((80,24)); return t.columns, t.lines
def vis(s): return len(ANSI_RE.sub("", s))

def get_device() -> dict:
    info = {}
    try:
        for l in open("/etc/os-release"):
            if l.startswith("PRETTY_NAME="): info["os"] = l.split("=",1)[1].strip().strip('"'); break
    except: info["os"] = "Linux"
    try: info["kernel"] = subprocess.run(["uname","-r"],capture_output=True,text=True).stdout.strip()
    except: info["kernel"] = "?"
    try:
        for l in open("/proc/cpuinfo"):
            if l.startswith("model name"): info["cpu"] = " ".join(l.split(":",1)[1].strip().split()[:3]); break
    except: info["cpu"] = "?"
    try:
        with open("/proc/meminfo") as f:
            for l in f:
                if l.startswith("MemTotal:"): tk = int(l.split()[1])
                elif l.startswith("MemAvailable:"): ak = int(l.split()[1])
        uk = tk - ak; info["ram"] = f"{uk//1024//1024}.{(uk//1024)%1024//100}/{tk//1024//1024}.{(tk//1024)%1024//100}G"
        info["ram_pct"] = int(uk/tk*100)
    except: info["ram"] = "?/?G"; info["ram_pct"] = 0
    try:
        up = float(open("/proc/uptime").read().split()[0])
        info["uptime"] = f"{int(up//3600)}h {int((up%3600)//60)}m"
    except: info["uptime"] = "?"
    try:
        h = rpc("/health"); info["model"] = "loaded" if h.get("model_loaded") else "no model"
    except: info["model"] = "offline"
    return info

def draw():
    global device_info
    cols, rows = ts(); device_info = get_device()
    sw = 30; cw = cols - sw - 1
    if cw < 44: cw = cols - 2; sw = 0

    out = [H]
    out.append("\033[2J\033[H")

    reserve = 5
    br = rows - reserve
    visible = messages[-br:] if len(messages) > br else messages

    left = []
    for msg in visible:
        role = msg.get("role","")
        text = msg.get("text","")
        extra = msg.get("extra","")
        rail = PRIMARY if role == "user" else (BLUE if role == "assistant" else MUTED)
        for w in _wrap(text, cw-6):
            left.append(f"  {rail}\u2503{R} {B}{w}{R}")
        if extra:
            for w in _wrap(extra, cw-6):
                left.append(f"  {MUTED}\u2503{R} {MUTED}{w}{R}")

    while len(left) < br:
        left.append("")

    right = []
    if sw > 0:
        rp = device_info.get("ram_pct",0)
        rc = GREEN if rp < 65 else (YELLOW if rp < 85 else RED)
        right.append(f"{BORDER}\u2502{R}  {B}Details{R}")
        right.append(f"{BORDER}\u2502{R}")
        right.append(f"{BORDER}\u2502{R}  session")
        right.append(f"{BORDER}\u2502{R}  {(session_id or '\u2014')[:18]}")
        right.append(f"{BORDER}\u2502{R}")
        right.append(f"{BORDER}\u2502{R}  model")
        right.append(f"{BORDER}\u2502{R}  {device_info.get('model','?')}")
        right.append(f"{BORDER}\u2502{R}")
        right.append(f"{BORDER}\u2502{R}  memory")
        right.append(f"{BORDER}\u2502{R}  {rc}{device_info.get('ram','?')}{R}")
        right.append(f"{BORDER}\u2502{R}")
        right.append(f"{BORDER}\u2502{R}  status")
        right.append(f"{BORDER}\u2502{R}  {status_text}")

    while len(right) < br:
        right.append(f"{BORDER}\u2502{R}")

    for i in range(br):
        l = left[i] if i < len(left) else ""
        r = right[i] if i < len(right) else ""
        if sw > 0:
            l_pad = cw - vis(l) + 2
            if l_pad < 0: l_pad = 0
            out.append(f"{l}{' ' * l_pad}{r}")
        else:
            out.append(l)

    mi = cw - 8
    d = input_text[-mi:] if len(input_text) > mi else input_text
    inp_text = f"  {BORDER}\u2503{R} {ELEMENT_BG}{d}{R}"
    inp_vis = vis(inp_text)
    inp_fill = cw - inp_vis
    if inp_fill > 0:
        inp_text += f"{ELEMENT_BG}{' ' * inp_fill}{R}"
    else:
        inp_text = inp_text[:cw]

    corner = f"  {BORDER}\u2579{R}"
    sep = f"{PANEL_BG}{ELEMENT_FG}{'\u2580' * cw}{R}"

    status_clean = ANSI_RE.sub("", status_text)
    hints_left = f"  {MUTED}{status_clean}{R}"
    hints_right = f"{MUTED}\u2318C quit{R}"
    h_left_vis = vis(hints_left)
    h_right_vis = vis(hints_right)
    hints_fill = cw - h_left_vis - h_right_vis - 4
    if hints_fill < 0: hints_fill = 0
    hints = f"{hints_left}{' ' * hints_fill}  {hints_right}"

    if sw > 0:
        sb = f"{BORDER}\u2502{R}"
        rows_widget = [
            (inp_text, cw),
            (corner, vis(corner)),
            (sep, cw),
            (hints, cw),
        ]
        for txt, w in rows_widget:
            pad_w = cw - w + 2
            if pad_w < 0: pad_w = 0
            out.append(f"{txt}{' ' * pad_w}{sb}")
    else:
        out.append(inp_text)
        out.append(corner)
        out.append(sep)
        out.append(hints)

    sys.stdout.write("\n".join(out)); sys.stdout.flush()

def _wrap(text, width):
    if not text: return [""]
    if len(text) <= width: return [text]
    lines = []
    while text:
        if len(text) <= width: lines.append(text); break
        sp = text.rfind(" ", 0, width+1)
        if sp == -1: sp = width
        lines.append(text[:sp]); text = text[sp:].lstrip()
    return lines

def add_msg(role, text, extra=""):
    messages.append({"role":role,"text":text,"extra":extra})

def set_status(s):
    global status_text; status_text = s; draw()

def getch():
    import termios, tty
    fd = sys.stdin.fileno(); old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd); ch = sys.stdin.read(1)
        if ch == "\x1b": ch += sys.stdin.read(2)
        return ch
    finally: termios.tcsetattr(fd, termios.TCSADRAIN, old)

def main():
    global input_text, cursor_pos, pending_sid, session_id

    signal.signal(signal.SIGWINCH, lambda *_: None)

    add_msg("assistant", "Hey cutie, we got some work to do here \u2014 what you wanna start with?")
    draw()

    while True:
        ch = getch()
        if ch in ("\x03", "\x04"): break

        if ch in ("\r", "\n"):
            line = input_text.strip(); input_text = ""; cursor_pos = 0; draw()
            if not line: continue
            if line in ("/exit","/quit"): break
            if line == "/help":
                add_msg("system", "/teach <k> <v>\n/knowledge\n/confirm\n/cancel\n/status\n/exit"); draw(); continue
            if line.startswith("/teach "):
                p = line[7:].split(" ",1)
                if len(p)==2:
                    try: rpc("/teach",{"key":p[0],"value":p[1]}); add_msg("assistant",f"Got it! Remembering: {p[0]} = {p[1]}")
                    except Exception as e: add_msg("assistant",f"Oops: {e}")
                else: add_msg("assistant","Usage: /teach <key> <value>")
                draw(); continue
            if line == "/knowledge":
                try:
                    r = rpc("/knowledge"); f = r.get("facts",{})
                    if f: add_msg("assistant","\n".join(f"  {k}: {v}" for k,v in f.items()))
                    else: add_msg("assistant","Nothing learned yet. Try /teach!")
                except Exception as e: add_msg("assistant",f"Oops: {e}")
                draw(); continue
            if line == "/status":
                try:
                    h = rpc("/health"); c = rpc("/config"); m = "loaded" if h.get("model_loaded") else "not loaded"
                    add_msg("system",f"Model: {m}\nDistro: {c.get('distro','?')}\nPkg: {c.get('pkg_manager','?')}")
                except: add_msg("assistant","Can't reach server.")
                draw(); continue
            if line == "/confirm":
                if pending_sid:
                    try:
                        rp = rpc("/confirm",{"session_id":pending_sid,"confirm":True}); ex = rp.get("executed")
                        if ex: add_msg("assistant",f"Confirmed \u2192 exit {ex.get('returncode',-1)}",ex.get("stdout",""))
                        pending_sid = None
                    except Exception as e: add_msg("assistant",f"Error: {e}")
                else: add_msg("assistant","Nothing to confirm.")
                draw(); continue
            if line == "/cancel":
                if pending_sid:
                    try: rpc("/confirm",{"session_id":pending_sid,"confirm":False}); add_msg("assistant","Cancelled."); pending_sid = None
                    except Exception as e: add_msg("assistant",f"Error: {e}")
                else: add_msg("assistant","Nothing to cancel.")
                draw(); continue

            add_msg("user", line)
            set_status(f"{YELLOW}generating{R}")
            try:
                d = {"query":line}
                if session_id: d["session_id"] = session_id
                if pending_sid: d["session_id"] = pending_sid
                rp = rpc("/ask", d); session_id = rp.get("session_id", session_id)
                if rp.get("requires_confirmation"): pending_sid = rp.get("session_id", pending_sid)
                a = rp.get("action","chat"); t = rp.get("response","") or rp.get("explanation","")
                if a == "command":
                    cmd = rp.get("command",""); ex = rp.get("executed")
                    if rp.get("requires_confirmation"): add_msg("assistant",f"Needs OK:\n  {cmd}","Type /confirm or /cancel")
                    elif ex:
                        o = ex.get("stdout","")[:500]; e = ex.get("stderr","")[:500]; x = ""
                        if o: x += f"\n{o}"
                        if e: x += f"\n{e}"
                        add_msg("assistant",f"`{cmd}` \u2192 exit {ex.get('returncode',-1)}",x.strip() if x.strip() else "")
                    else: add_msg("assistant",f"{t}\n  {cmd}")
                    set_status(f"{GREEN}command{R}")
                elif a == "refuse": add_msg("assistant",f"{RED}{t}{R}"); set_status(f"{RED}refused{R}")
                elif a == "clarify": add_msg("assistant",t); set_status(f"{MUTED}idle{R}")
                else: add_msg("assistant",t); set_status(f"{MUTED}idle{R}")
            except requests.exceptions.ConnectionError: add_msg("assistant","Can't reach the server."); set_status(f"{RED}offline{R}")
            except Exception as e: add_msg("assistant",f"Something: {e}"); set_status(f"{RED}error{R}")

        elif ch == "\x7f":
            if cursor_pos > 0: input_text = input_text[:cursor_pos-1] + input_text[cursor_pos:]; cursor_pos -= 1; draw()
        elif ch == "\x1b[D":
            if cursor_pos > 0: cursor_pos -= 1; draw()
        elif ch == "\x1b[C":
            if cursor_pos < len(input_text): cursor_pos += 1; draw()
        elif ch in ("\x1b[A","\x1b[B"): pass
        elif len(ch) == 1 and ch.isprintable():
            input_text = input_text[:cursor_pos] + ch + input_text[cursor_pos:]; cursor_pos += 1; draw()

    sys.stdout.write(f"{S}\n"); sys.stdout.flush()

if __name__ == "__main__": main()
