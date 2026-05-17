"""scanner.py — System scanner for GurtAi.

Collects system data across architecture, security, health,
filesystem, and software categories, with heuristic pass/fail/warn analysis
and actionable recommendations with auto-fix commands.
"""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
from typing import Any


def _run(cmd: list[str], timeout: int = 5) -> tuple[str, str, int]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip(), r.stderr.strip(), r.returncode
    except Exception:
        return "", "", -1


def _which(name: str) -> bool:
    return shutil.which(name) is not None


def _mem_info() -> dict[str, int]:
    info: dict[str, int] = {}
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 2:
                    key = parts[0].rstrip(":")
                    try:
                        info[key] = int(parts[1])
                    except ValueError:
                        pass
    except Exception:
        pass
    return info


def _disk_usage(path: str) -> dict[str, Any]:
    try:
        du = shutil.disk_usage(path)
        return {
            "total": du.total,
            "used": du.used,
            "free": du.free,
            "percent": round(du.used / du.total * 100, 1),
        }
    except Exception:
        return {"total": 0, "used": 0, "free": 0, "percent": 0}


def _load_avg() -> tuple[float, float, float]:
    try:
        with open("/proc/loadavg") as f:
            parts = f.read().split()
            return float(parts[0]), float(parts[1]), float(parts[2])
    except Exception:
        return 0.0, 0.0, 0.0


def scan_all() -> dict[str, Any]:
    categories = []
    categories.append(_scan_architecture())
    categories.append(_scan_security())
    categories.append(_scan_health())
    categories.append(_scan_filesystem())
    categories.append(_scan_software())
    return {"categories": categories}


def scan_all_raw() -> dict[str, Any]:
    """Return raw system data without heuristic analysis."""
    raw: dict[str, Any] = {}

    mem = _mem_info()
    raw["memory"] = {
        "total_kb": mem.get("MemTotal", 0),
        "available_kb": mem.get("MemAvailable", 0),
        "swap_total_kb": mem.get("SwapTotal", 0),
        "swap_free_kb": mem.get("SwapFree", 0),
    }

    raw["cpu"] = {
        "cores": os.cpu_count() or 1,
        "arch": os.uname().machine,
        "model": "unknown",
    }
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("model name"):
                    raw["cpu"]["model"] = line.split(":", 1)[1].strip()
                    break
    except Exception:
        pass

    raw["kernel"] = os.uname().release
    raw["os"] = " ".join(os.uname())[:200]

    du_root = _disk_usage("/")
    raw["disk_root"] = {
        "total_gb": round(du_root["total"] / 1024**3, 1),
        "used_gb": round(du_root["used"] / 1024**3, 1),
        "free_gb": round(du_root["free"] / 1024**3, 1),
        "percent": du_root["percent"],
    }

    load1, load5, load15 = _load_avg()
    raw["load"] = {"1m": load1, "5m": load5, "15m": load15}

    try:
        with open("/proc/uptime") as f:
            raw["uptime_seconds"] = float(f.read().split()[0])
    except Exception:
        pass

    return raw


def _i(label: str, status: str, detail: str, recommendation: str = "",
       auto_fix: str = "") -> dict[str, Any]:
    """Helper to build a scan item dict."""
    item: dict[str, Any] = {
        "label": label,
        "status": status,
        "detail": detail,
    }
    if recommendation:
        item["recommendation"] = recommendation
    if auto_fix:
        item["auto_fix"] = auto_fix
    return item


def _scan_architecture() -> dict[str, Any]:
    items: list[dict[str, Any]] = []

    cpu_model = "unknown"
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("model name"):
                    cpu_model = line.split(":", 1)[1].strip()
                    break
    except Exception:
        pass
    cores = os.cpu_count() or 1
    arch = os.uname().machine
    items.append(_i("CPU", "info", f"{cpu_model} ({cores} cores, {arch})"))

    mem = _mem_info()
    total_kb = mem.get("MemTotal", 0)
    avail_kb = mem.get("MemAvailable", 0)
    total_gb = round(total_kb / 1024 / 1024, 1)
    avail_gb = round(avail_kb / 1024 / 1024, 1)
    if avail_gb < 1:
        items.append(_i("RAM", "fail", f"{total_gb} GB total, {avail_gb} GB available",
                         "Close heavy applications or add more RAM"))
    elif avail_gb < 2:
        items.append(_i("RAM", "warn", f"{total_gb} GB total, {avail_gb} GB available",
                         "Free memory by closing unused applications"))
    else:
        items.append(_i("RAM", "pass", f"{total_gb} GB total, {avail_gb} GB available"))

    swap_total = mem.get("SwapTotal", 0)
    swap_total_gb = round(swap_total / 1024 / 1024, 1)
    if swap_total == 0:
        items.append(_i("Swap", "warn", "No swap configured",
                         "Add a swap file to improve memory management",
                         "sudo fallocate -l 4G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile && echo '/swapfile none swap defaults 0 0' | sudo tee -a /etc/fstab"))
    else:
        swap_free = mem.get("SwapFree", 0)
        pct = round((swap_total - swap_free) / swap_total * 100, 1)
        if pct > 80:
            items.append(_i("Swap", "fail", f"{swap_total_gb} GB total, {pct}% used",
                             "Swap is nearly full — close memory-heavy processes or add more swap"))
        elif pct > 50:
            items.append(_i("Swap", "warn", f"{swap_total_gb} GB total, {pct}% used",
                             "Swap usage is elevated — consider closing unused applications"))
        else:
            items.append(_i("Swap", "pass", f"{swap_total_gb} GB total, {pct}% used"))

    for path, name in [("/", "Root (/)"), ("/home", "/home")]:
        du = _disk_usage(path)
        if du["total"] == 0:
            continue
        pct = du["percent"]
        total_s = f"{round(du['total'] / 1024**3, 1)} GB"
        free_s = f"{round(du['free'] / 1024**3, 1)} GB"
        if pct > 90:
            items.append(_i(f"Disk {name}", "fail", f"{pct}% used ({free_s} free of {total_s})",
                             "Disk critically full — remove large files, clean logs, and uninstall unused packages",
                             f"sudo journalctl --vacuum-size=500M && sudo pacman -Sc --noconfirm"))
        elif pct > 75:
            items.append(_i(f"Disk {name}", "warn", f"{pct}% used ({free_s} free of {total_s})",
                             "Disk is filling up — consider cleaning cache and old logs",
                             "sudo journalctl --vacuum-size=1G && sudo pacman -Sc --noconfirm"))
        else:
            items.append(_i(f"Disk {name}", "pass", f"{pct}% used ({free_s} free of {total_s})"))

    items.append(_i("Kernel", "info", os.uname().release))

    try:
        with open("/proc/uptime") as f:
            secs = float(f.read().split()[0])
        d, r = divmod(secs, 86400)
        h, r = divmod(r, 3600)
        m = r // 60
        uptime_s = f"{int(d)}d {int(h)}h {int(m)}m"
    except Exception:
        uptime_s = "unknown"
    items.append(_i("Uptime", "info", uptime_s))

    return {"name": "Architecture", "icon": "\U0001f4bb", "items": items}


def _scan_security() -> dict[str, Any]:
    items: list[dict[str, Any]] = []

    firewall = False
    if _which("ufw"):
        out, _, _ = _run(["ufw", "status"])
        if "active" in out.lower():
            firewall = True
    elif _which("iptables"):
        out, _, rc = _run(["iptables", "-L", "-n"], timeout=3)
        if rc == 0 and ("policy DROP" in out or "policy REJECT" in out):
            firewall = True
        elif rc == 0 and out.count("Chain") > 3:
            firewall = True
    if firewall:
        items.append(_i("Firewall", "pass", "Active"))
    else:
        items.append(_i("Firewall", "fail", "No firewall detected",
                         "Enable a firewall to protect your system from network threats",
                         "sudo ufw --force enable && sudo ufw default deny incoming && sudo ufw default allow outgoing"))

    if _which("lastb") and os.path.exists("/var/log/btmp"):
        out, _, _ = _run(["lastb", "-n", "20"], timeout=3)
        lines = [l for l in out.split("\n") if l.strip() and "btmp" not in l]
        count = len(lines)
        if count == 0:
            items.append(_i("Failed Logins", "pass", "None"))
        elif count < 10:
            items.append(_i("Failed Logins", "warn", f"{count} failed attempts (recent)",
                             "Check /var/log/auth.log for suspicious activity"))
        else:
            items.append(_i("Failed Logins", "fail", f"{count} failed attempts (recent)",
                             "Many failed logins detected — investigate possible brute-force attempts",
                             "sudo journalctl -u sshd --since '1 hour ago' | grep 'Failed password'"))
    else:
        items.append(_i("Failed Logins", "info", "Cannot check (no lastb/btmp)"))

    if _which("ss"):
        out, _, _ = _run(["ss", "-tlnp"], timeout=3)
        n = len([l for l in out.split("\n") if "LISTEN" in l])
        items.append(_i("Listening Ports", "info", f"{n} TCP ports"))

    ssh_cfg = "/etc/ssh/sshd_config"
    if os.path.exists(ssh_cfg):
        root = "unknown"
        passwd = "unknown"
        try:
            with open(ssh_cfg) as f:
                for line in f:
                    s = line.strip()
                    if s.startswith("PermitRootLogin"):
                        root = s.split()[-1].lower()
                    elif s.startswith("PasswordAuthentication"):
                        passwd = s.split()[-1].lower()
        except Exception:
            pass
        issues = []
        if root in ("yes",):
            issues.append("root login allowed")
        if passwd == "yes":
            issues.append("password auth enabled")
        if issues:
            items.append(_i("SSH Config", "warn", "; ".join(issues),
                             "Harden SSH: disable root login and use key-based auth only",
                             "sudo sed -i 's/^PermitRootLogin.*/PermitRootLogin no/' /etc/ssh/sshd_config && sudo sed -i 's/^PasswordAuthentication.*/PasswordAuthentication no/' /etc/ssh/sshd_config && sudo systemctl restart sshd"))
        else:
            items.append(_i("SSH Config", "pass", "Hardened"))
    else:
        items.append(_i("SSH Config", "info", "Not installed"))

    if _which("find"):
        out, _, _ = _run(["find", "/usr", "/bin", "/sbin", "-type", "f", "-perm", "-4000", "-perm", "-o+w"], timeout=5)
        bad_suid = [l for l in out.split("\n") if l.strip()]
        if bad_suid:
            items.append(_i("SUID Files", "fail", f"{len(bad_suid)} dangerous",
                             "Review and remove unnecessary SUID permissions on listed files"))
        else:
            items.append(_i("SUID Files", "pass", "Clean"))

    return {"name": "Security", "icon": "\U0001f6e1\ufe0f", "items": items}


def _scan_health() -> dict[str, Any]:
    items: list[dict[str, Any]] = []

    l1, l5, l15 = _load_avg()
    cores = os.cpu_count() or 1
    ratio = l1 / cores if cores > 0 else 0
    if ratio > 2:
        items.append(_i("Load", "fail", f"{l1}, {l5}, {l15} ({cores}c)",
                         "System overloaded — check for runaway processes with 'top' or 'htop'"))
    elif ratio > 1:
        items.append(_i("Load", "warn", f"{l1}, {l5}, {l15} ({cores}c)",
                         "Load is elevated — investigate with 'top'"))
    else:
        items.append(_i("Load", "pass", f"{l1}, {l5}, {l15} ({cores}c)"))

    if _which("systemctl"):
        out, _, _ = _run(["systemctl", "--failed", "--no-pager"], timeout=5)
        failed = [l for l in out.split("\n") if "loaded" in l and "failed" in l]
        if failed:
            names = []
            for l in failed:
                parts = l.split()
                if parts:
                    names.append(parts[0])
            items.append(_i("Services", "fail", f"{len(failed)} failed: {', '.join(names[:3])}",
                             f"Check failed services with: sudo systemctl status {' '.join(names[:3])}",
                             f"sudo systemctl restart {' '.join(names[:3])}"))
        else:
            items.append(_i("Services", "pass", "All running"))
    else:
        items.append(_i("Services", "info", "systemctl unavailable"))

    if _which("journalctl"):
        out, _, _ = _run(["journalctl", "-p", "3", "-n", "20", "--no-pager"], timeout=5)
        crit = [l for l in out.split("\n") if l.strip() and "--" not in l]
        if crit:
            items.append(_i("Recent Errors", "warn", f"{len(crit)} critical",
                             "Check journal for details: journalctl -p 3 -xn --no-pager",
                             "sudo journalctl --vacuum-time=7d"))
        else:
            items.append(_i("Recent Errors", "pass", "None"))
    else:
        items.append(_i("Recent Errors", "info", "journalctl unavailable"))

    if os.path.exists("/sys/block/zram0"):
        items.append(_i("Zram", "info", "Active"))

    temps = []
    for p in glob.glob("/sys/class/thermal/thermal_zone*/temp"):
        try:
            with open(p) as f:
                temps.append(int(f.read().strip()) / 1000)
        except Exception:
            pass
    if temps:
        mx = max(temps)
        if mx > 80:
            items.append(_i("Temperature", "fail", f"{mx:.0f}\u00b0C max",
                             "System is overheating — check fans and cooling"))
        elif mx > 70:
            items.append(_i("Temperature", "warn", f"{mx:.0f}\u00b0C max",
                             "Temperature is elevated — ensure proper ventilation"))
        else:
            items.append(_i("Temperature", "pass", f"{mx:.0f}\u00b0C max"))

    return {"name": "System Health", "icon": "\u2699\ufe0f", "items": items}


def _scan_filesystem() -> dict[str, Any]:
    items: list[dict[str, Any]] = []

    try:
        with open("/proc/mounts") as f:
            mounts = f.read()
        root = [l for l in mounts.split("\n") if l.startswith("/dev/") and " / " in l]
        if root:
            parts = root[0].split()
            opts = parts[3] if len(parts) > 3 else ""
            items.append(_i("Mount Options (/)", "pass",
                             f"noexec={'noexec' in opts} nodev={'nodev' in opts} nosuid={'nosuid' in opts}"))
    except Exception:
        pass

    try:
        log_bytes = 0
        for dp, dn, fn in os.walk("/var/log"):
            for f in fn:
                fp = os.path.join(dp, f)
                try:
                    if os.path.isfile(fp):
                        log_bytes += os.path.getsize(fp)
                except Exception:
                    pass
        log_gb = round(log_bytes / 1024**3, 1)
        if log_gb > 5:
            items.append(_i("Log Size", "fail", f"{log_gb} GB in /var/log",
                             "Logs are using too much space — clean old logs",
                             "sudo journalctl --vacuum-size=500M && sudo rm -rf /var/log/*.gz /var/log/*.[0-9] 2>/dev/null; true"))
        elif log_gb > 2:
            items.append(_i("Log Size", "warn", f"{log_gb} GB in /var/log",
                             "Logs are growing — consider setting log rotation limits",
                             "sudo journalctl --vacuum-size=1G"))
        else:
            items.append(_i("Log Size", "pass", f"{log_gb} GB in /var/log"))
    except Exception:
        pass

    return {"name": "Filesystem", "icon": "\U0001f4c1", "items": items}


def _scan_software() -> dict[str, Any]:
    items: list[dict[str, Any]] = []

    if _which("checkupdates"):
        out, _, _ = _run(["checkupdates"], timeout=30)
        count = len([l for l in out.split("\n") if l.strip()])
        if count == 0:
            items.append(_i("Updates", "pass", "Up to date"))
        elif count < 20:
            items.append(_i("Updates", "warn", f"{count} available",
                             "Install updates soon to get security fixes",
                             "sudo pacman -Syu --noconfirm"))
        else:
            items.append(_i("Updates", "fail", f"{count} available",
                             "Many updates pending — install them to keep the system secure",
                             "sudo pacman -Syu --noconfirm"))
    elif _which("apt"):
        out, _, _ = _run(["apt", "list", "--upgradable"], timeout=30)
        count = len([l for l in out.split("\n") if "/" in l and "upgradable" in l])
        if count == 0:
            items.append(_i("Updates", "pass", "Up to date"))
        elif count < 20:
            items.append(_i("Updates", "warn", f"{count} available",
                             "Install updates soon",
                             "sudo apt update && sudo apt upgrade -y"))
        else:
            items.append(_i("Updates", "fail", f"{count} available",
                             "Many updates pending",
                             "sudo apt update && sudo apt upgrade -y"))
    else:
        items.append(_i("Updates", "info", "Cannot check"))

    if _which("pacman"):
        out, _, _ = _run(["pacman", "-Qtdq"], timeout=10)
        orphans = [l for l in out.split("\n") if l.strip()]
        if orphans:
            items.append(_i("Orphans", "warn", f"{len(orphans)} orphan packages",
                             "Remove orphaned packages to free space and reduce clutter",
                             "sudo pacman -Rns $(pacman -Qtdq) --noconfirm"))
        else:
            items.append(_i("Orphans", "pass", "None"))

    return {"name": "Software", "icon": "\U0001f4e6", "items": items}
