"""openhop-style WebView2 front end for kevin hop.

The HTML is openhop's own UI (MIT, Copyright 2026 Avatar / ShadowySphinx).
kevin-hop keeps it as the base and injects its theme layer server-side, so the
SIMPLE / ADVANCED / RANKING views match openhop 1:1 in the default theme.
This module supplies the Python bridge behind ``window.pywebview.api``.
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import html as html_mod
import ipaddress
import json
import os
import random
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib import request as urllib_request
from urllib.parse import urlparse

try:
    import winreg
except ImportError:  # pragma: no cover - non-Windows fallback
    winreg = None

from . import __version__ as _PKG_VERSION

APP_VERSION = str(_PKG_VERSION).strip() or "1.1.0"
WINDOW_TITLE = f"kevin hop {APP_VERSION}"
MIN_W, MIN_H = 980, 680  # openhop's minimum; pywebview applies it to the frameless outer window
CREATE_W, CREATE_H = 1180, 680  # pywebview drops the 16x39 frame, giving the 1164x641 client of the screenshot
MIN_CLIENT_W, MIN_CLIENT_H = MIN_W - 16, MIN_H - 39
BACKGROUND = "#0a0d13"
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
CREATE_NEW_PROCESS_GROUP = 0x00000200 if os.name == "nt" else 0


# ---------------------------------------------------------------------------
# pywebview + pythonnet bootstrap.  CoreCLR is required on this machine; the
# env vars must be in place before clr / webview are imported.
# ---------------------------------------------------------------------------
def _resource_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def _runtime_config() -> Path:
    candidates = (
        _resource_dir() / "_rtcfg" / "pythonnet.runtimeconfig.json",
        Path(__file__).resolve().parent.parent / "_rtcfg" / "pythonnet.runtimeconfig.json",
    )
    for path in candidates:
        if path.is_file():
            return path
    fallback = Path(tempfile.gettempdir()) / "kevinhop" / "pythonnet.runtimeconfig.json"
    if not fallback.is_file():
        fallback.parent.mkdir(parents=True, exist_ok=True)
        fallback.write_text(
            json.dumps(
                {
                    "runtimeOptions": {
                        "tfm": "net9.0",
                        "frameworks": [
                            {"name": "Microsoft.NETCore.App", "version": "9.0.0"},
                            {"name": "Microsoft.WindowsDesktop.App", "version": "9.0.0"},
                        ],
                    }
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    return fallback


os.environ.setdefault("PYTHONNET_RUNTIME", "coreclr")
os.environ.setdefault("PYTHONNET_CORECLR_RUNTIME_CONFIG", str(_runtime_config()))

try:
    import clr  # noqa: E402

    clr.AddReference("Microsoft.Win32.SystemEvents")
    import webview  # noqa: E402
except Exception as exc:  # pragma: no cover - the Tk UI remains the fallback
    raise RuntimeError(f"WebView2/pythonnet is not available: {exc}") from exc

from . import config, engine as engine_mod, plan as plan_mod, themes, warp  # noqa: E402

AUTOSTART_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_NAME = "kevin-hop"


def _is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _autostart_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    script = Path(__file__).resolve().parent.parent / "run.py"
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    if pyw.is_file():
        exe = pyw
    return f'"{exe}" "{script}"'


def _autostart_registered() -> bool:
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, AUTOSTART_NAME)
        return True
    except (OSError, FileNotFoundError):
        return False


def _set_autostart(on: bool) -> tuple[bool, str]:
    if winreg is None:
        return False, "Autostart is only available on Windows."
    try:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if on:
                winreg.SetValueEx(key, AUTOSTART_NAME, 0, winreg.REG_SZ, _autostart_command())
            else:
                try:
                    winreg.DeleteValue(key, AUTOSTART_NAME)
                except FileNotFoundError:
                    pass
        return True, ""
    except OSError as exc:
        return False, f"Could not update Windows autostart: {exc}"


def _next_daily_reset() -> float:
    """Next daily reset (~01:05 UTC, when free limits refill), as a unix timestamp."""
    now = datetime.now(timezone.utc)
    target = now.replace(hour=1, minute=5, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return target.timestamp()


def _log(message: str) -> None:
    try:
        path = config.config_dir() / "webui.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {message}\n")
    except Exception:
        pass


def _load_ui_html() -> str:
    candidates = (
        _resource_dir() / "kevinhop" / "ui" / "index.html",
        _resource_dir() / "ui" / "index.html",
        Path(__file__).resolve().parent / "ui" / "index.html",
    )
    for path in candidates:
        if path.is_file():
            return path.read_text(encoding="utf-8")
    raise FileNotFoundError("ui/index.html is missing")


def _load_ui_asset(name: str) -> str:
    candidates = (
        _resource_dir() / "kevinhop" / "ui" / name,
        _resource_dir() / "ui" / name,
        Path(__file__).resolve().parent / "ui" / name,
    )
    for path in candidates:
        if path.is_file():
            return path.read_text(encoding="utf-8")
    return ""


def _script_json(value: Any) -> str:
    """JSON that is safe to embed inside an inline <script> element."""
    return (
        json.dumps(value, ensure_ascii=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )


def _build_ui_html(theme_id: str, themes_meta: list[dict] | None = None) -> str:
    """openhop's HTML with kevin-hop's theme layer injected (index.html itself stays stock)."""
    html = _load_ui_html()
    meta = themes_meta if isinstance(themes_meta, list) and themes_meta else themes.list_meta()
    head = (
        f'<style id="kh-theme">\n{themes.css_for(theme_id)}\n</style>\n'
        f'<style id="kh-css">\n{_load_ui_asset("kevin.css")}\n</style>\n'
        f"<script>window.__KH_THEME__ = {_script_json(themes.normalize(theme_id))}; "
        f"window.__KH_VERSION__ = {_script_json(APP_VERSION)}; "
        f"window.__KH_THEMES__ = {_script_json(meta)}; "
        f"window.__KH_STYLE_DEFAULTS__ = {_script_json(themes.DEFAULT_CUSTOM)}; "
        f"window.__KH_MAX_CUSTOM__ = {int(themes.MAX_CUSTOM)};</script>\n"
    )
    html = html.replace("</head>", head + "</head>", 1)
    script = f"<script>\n{_load_ui_asset('kevin.js')}\n</script>\n"
    idx = html.rfind("</body>")
    if idx < 0:
        return html + script
    return html[:idx] + script + html[idx:]


def _normalize_v6_64(addr: str) -> str:
    clean = (addr or "").strip().split("%", 1)[0]
    if not clean:
        return ""
    try:
        if ":" not in clean:
            return str(ipaddress.IPv4Address(clean))
        return str(ipaddress.IPv6Network(clean + "/64", strict=False).network_address)
    except ValueError:
        return clean


def _is_cloudflare(addr: str) -> bool:
    low = (addr or "").strip().lower()
    return (
        low.startswith("2a09:bac")
        or low.startswith("2606:4700:")
        or low.startswith("104.28.")
    )


# ---------------------------------------------------------------------------
# Small read-only OpenCode database reader (token totals + project/chat counts)
# ---------------------------------------------------------------------------
OPENCODE_DATA_DIR = Path.home() / ".local" / "share" / "opencode"
TOKEN_CACHE_SECONDS = 60.0


def _opencode_db() -> Path:
    default = OPENCODE_DATA_DIR / "opencode.db"
    best, best_t = default, -1.0
    try:
        for db in OPENCODE_DATA_DIR.glob("opencode*.db"):
            if not db.is_file():
                continue
            stamp = db.stat().st_mtime
            wal = db.with_name(db.name + "-wal")
            if wal.is_file():
                stamp = max(stamp, wal.stat().st_mtime)
            if stamp > best_t:
                best, best_t = db, stamp
    except OSError:
        pass
    return best


def _opencode_db_stamp() -> tuple[str, float]:
    """(path, mtime) fingerprint so cached reads refresh as soon as OpenCode writes."""
    path = _opencode_db()
    try:
        stamp = path.stat().st_mtime
        wal = path.with_name(path.name + "-wal")
        if wal.is_file():
            stamp = max(stamp, wal.stat().st_mtime)
        return str(path), float(stamp)
    except OSError:
        return str(path), 0.0


def _read_token_stats() -> dict:
    empty = {
        "ok": False,
        "total": 0,
        "input": 0,
        "output": 0,
        "cache_read": 0,
        "cache_write": 0,
        "reasoning": 0,
        "cost": 0.0,
        "sessions": 0,
        "projects": 0,
        "updated": 0,
    }
    path = _opencode_db()
    if not path.is_file():
        return empty
    try:
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=1.0)
        try:
            conn.execute("PRAGMA query_only = ON")
            row = conn.execute(
                "SELECT COUNT(*), COUNT(DISTINCT project_id), "
                "COALESCE(SUM(tokens_input), 0), COALESCE(SUM(tokens_output), 0), "
                "COALESCE(SUM(tokens_cache_read), 0), COALESCE(SUM(tokens_cache_write), 0), "
                "COALESCE(SUM(tokens_reasoning), 0), COALESCE(SUM(cost), 0), MAX(time_updated) "
                "FROM session_v2"
            ).fetchone()
        finally:
            conn.close()
        sessions, projects, inp, out, cache_read, cache_write, reasoning, cost, updated = row
        inp, out = int(inp or 0), int(out or 0)
        cache_read, cache_write = int(cache_read or 0), int(cache_write or 0)
        reasoning = int(reasoning or 0)
        total = inp + out + cache_read + cache_write
        return {
            "ok": True,
            "total": total,
            "input": inp,
            "output": out,
            "cache_read": cache_read,
            "cache_write": cache_write,
            "reasoning": reasoning,
            "cost": float(cost or 0.0),
            "sessions": int(sessions or 0),
            "projects": int(projects or 0),
            "updated": int((updated or 0) / 1000) if updated and updated > 10_000_000_000 else int(updated or 0),
        }
    except (sqlite3.Error, OSError, ValueError):
        return empty


def _read_db_counts() -> dict:
    path = _opencode_db()
    if not path.is_file():
        return {"projects": 0, "sessions": 0}
    try:
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=1.0)
        try:
            conn.execute("PRAGMA query_only = ON")
            projects = conn.execute("SELECT COUNT(*) FROM project").fetchone()[0]
            sessions = conn.execute("SELECT COUNT(*) FROM session_v2").fetchone()[0]
        finally:
            conn.close()
        return {"projects": int(projects or 0), "sessions": int(sessions or 0)}
    except (sqlite3.Error, OSError):
        return {"projects": 0, "sessions": 0}


# ---------------------------------------------------------------------------
# Local feature helpers (ranking, report, VPN scan, notifications)
# ---------------------------------------------------------------------------
CLEAN_ENDPOINTS = [
    "162.159.192.1:2408",
    "162.159.193.1:2408",
    "162.159.195.1:2408",
    "162.159.204.1:2408",
]
RANK_HANDLE_RE = re.compile(r"^[A-Za-z0-9_.-]{1,20}$")
RANK_RESERVED = {
    "openhop", "kevinhop", "kevin-hop", "admin", "administrator", "root", "system",
    "support", "mod", "moderator", "staff", "official", "null", "undefined", "me",
}
RANK_BLOCKED = {"fuck", "shit", "bitch", "cunt", "nigger", "faggot", "asshole", "hitler"}
RANK_HANDLE_WAIT = 7 * 86400
REPORT_MAX_FILES = 5
REPORT_MAX_BYTES = 7 * 1024 * 1024
REPORT_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
REPORT_TEXT_EXTS = {".log", ".txt"}
REPORT_EXTS = REPORT_IMAGE_EXTS | REPORT_TEXT_EXTS
REPORT_RATE_SECONDS = 30.0
KNOWN_VPNS = [
    {"id": "protonvpn", "name": "Proton VPN", "plan": "free", "match": ("proton vpn", "protonvpn")},
    {"id": "nordvpn", "name": "NordVPN", "plan": "paid", "match": ("nordvpn", "nord vpn")},
    {"id": "expressvpn", "name": "ExpressVPN", "plan": "paid", "match": ("expressvpn", "express vpn")},
    {"id": "surfshark", "name": "Surfshark", "plan": "paid", "match": ("surfshark",)},
    {"id": "windscribe", "name": "Windscribe", "plan": "free", "match": ("windscribe",)},
    {"id": "mullvad", "name": "Mullvad VPN", "plan": "paid", "match": ("mullvad",)},
    {"id": "cyberghost", "name": "CyberGhost", "plan": "paid", "match": ("cyberghost", "cyberghost")},
    {"id": "pia", "name": "Private Internet Access", "plan": "paid", "match": ("private internet access",)},
    {"id": "tunnelbear", "name": "TunnelBear", "plan": "free", "match": ("tunnelbear",)},
]


def _read_opencode_usage() -> dict:
    """Aggregate assistant usage from OpenCode's SQLite DB (strictly read-only)."""
    out = {
        "ok": False, "msgs": 0, "output": 0, "input": 0, "cache_read": 0, "cache_write": 0,
        "longest": 0, "duration_ms": 0, "models": {}, "hours": [0] * 24, "days": {},
        "weeks": {}, "sessions": set(),
    }
    path = _opencode_db()
    if not path.is_file():
        return out
    try:
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=1.5)
        try:
            conn.execute("PRAGMA query_only = ON")
            rows = conn.execute(
                "SELECT session_id, time_created, "
                "json_extract(data,'$.tokens.output'), json_extract(data,'$.tokens.input'), "
                "json_extract(data,'$.tokens.cache.read'), json_extract(data,'$.tokens.cache.write'), "
                "json_extract(data,'$.modelID'), "
                "json_extract(data,'$.time.created'), json_extract(data,'$.time.completed') "
                "FROM message WHERE json_extract(data,'$.role')='assistant'"
            ).fetchall()
        finally:
            conn.close()
    except (sqlite3.Error, OSError, ValueError):
        return out
    out["ok"] = True
    for sid, created, output, inp, cache_r, cache_w, model, t_created, t_done in rows:
        try:
            output_i = max(0, int(output or 0))
            inp_i = max(0, int(inp or 0))
            cr_i = max(0, int(cache_r or 0))
            cw_i = max(0, int(cache_w or 0))
        except (TypeError, ValueError):
            continue
        ts = created or t_created or 0
        try:
            ts = int(ts)
        except (TypeError, ValueError):
            ts = 0
        if ts > 10_000_000_000:
            ts //= 1000
        out["msgs"] += 1
        out["output"] += output_i
        out["input"] += inp_i
        out["cache_read"] += cr_i
        out["cache_write"] += cw_i
        out["longest"] = max(out["longest"], output_i)
        if sid:
            out["sessions"].add(sid)
        try:
            if t_created and t_done and int(t_done) > int(t_created):
                out["duration_ms"] += int(t_done) - int(t_created)
        except (TypeError, ValueError):
            pass
        model_name = str(model or "unknown")
        out["models"][model_name] = out["models"].get(model_name, 0) + output_i
        if ts > 0:
            tm = time.gmtime(ts)
            out["hours"][tm.tm_hour] += output_i
            day = time.strftime("%Y-%m-%d", tm)
            out["days"][day] = out["days"].get(day, 0) + output_i
            week = time.strftime("%G-W%V", tm)
            bucket = out["weeks"].setdefault(week, {"output": 0, "cache_read": 0, "msgs": 0})
            bucket["output"] += output_i
            bucket["cache_read"] += cr_i
            bucket["msgs"] += 1
    return out


def _rank_week_key(now: float | None = None) -> str:
    return time.strftime("%G-W%V", time.gmtime(now if now is not None else time.time()))


def _validate_handle(handle: object) -> tuple[str, str]:
    clean = str(handle or "").strip().lstrip("@")
    if not clean:
        return "", "handle_empty"
    if len(clean) > 20:
        return clean, "handle_long"
    if not RANK_HANDLE_RE.match(clean):
        return clean, "handle_chars"
    low = clean.lower()
    if low in RANK_RESERVED:
        return clean, "handle_reserved"
    if low in RANK_BLOCKED:
        return clean, "handle_blocked"
    return clean, ""


def _valid_proxy_line(line: str) -> bool:
    text = line.strip()
    if not text or text.startswith("#"):
        return False
    if "://" in text:
        text = text.split("://", 1)[1]
    if "@" in text:
        hostport = text.rsplit("@", 1)[1]
    else:
        parts = text.split(":")
        hostport = ":".join(parts[:2]) if len(parts) >= 2 else text
    if hostport.startswith("["):
        return False
    host, _, port = hostport.partition(":")
    if not host or not port.isdigit():
        return False
    try:
        return 1 <= int(port) <= 65535
    except ValueError:
        return False


def _notify_windows(title: str, body: str) -> bool:
    """Best-effort native Windows notification (tray balloon); never raises."""
    if os.name != "nt":
        return False
    def _q(value: str) -> str:
        return str(value or "").replace("'", "''")
    ps = (
        "$ErrorActionPreference = 'Stop'; try { "
        "Add-Type -AssemblyName System.Windows.Forms; Add-Type -AssemblyName System.Drawing; "
        "$ni = New-Object System.Windows.Forms.NotifyIcon; "
        "$ni.Icon = [System.Drawing.SystemIcons]::Information; "
        f"$ni.BalloonTipTitle = '{_q(title)}'; "
        f"$ni.BalloonTipText = '{_q(body)}'; "
        "$ni.BalloonTipIcon = [System.Windows.Forms.ToolTipIcon]::Info; "
        "$ni.Visible = $true; "
        "$ni.ShowBalloonTip(6000); "
        "Start-Sleep -Milliseconds 6500; "
        "$ni.Visible = $false; $ni.Dispose(); "
        "} catch { Write-Error $_; exit 1 }"
    )
    try:
        encoded = base64.b64encode(ps.encode("utf-16-le")).decode("ascii")
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
            capture_output=True, timeout=12.0, creationflags=CREATE_NO_WINDOW,
        )
        if result.returncode == 0:
            return True
        try:
            ctypes.windll.user32.MessageBeep(0x40)
        except Exception:
            pass
        return False
    except Exception:
        try:
            ctypes.windll.user32.MessageBeep(0x40)
        except Exception:
            pass
        return False


def _wg_dir() -> Path:
    return config.config_dir() / "kevinhop_wireguard"


def _parse_wg_conf(text: str, filename: str) -> dict:
    label = Path(filename).stem
    endpoint = ""
    exit_ip = ""
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#") and line.lstrip("# ").strip():
            comment = line.lstrip("# ").strip()
            if not label or label.lower().startswith(("wg", "proton", "config")):
                label = comment[:40]
        if "=" in line:
            key, value = [p.strip() for p in line.split("=", 1)]
            low = key.lower()
            if low == "endpoint" and not endpoint:
                endpoint = value
            elif low == "address" and not exit_ip:
                exit_ip = value.split(",", 1)[0].strip()
    return {"label": label, "endpoint": endpoint, "exit_ip": exit_ip}


def _valid_hostport(endpoint: str) -> bool:
    host, sep, port = str(endpoint or "").rpartition(":")
    return bool(sep and host and port.isdigit() and 1 <= int(port) <= 65535)


def _tcp_latency(endpoint: str, timeout: float = 1.5) -> int:
    """Measure RTT to a WARP endpoint. The tunnel itself is UDP, so probe TCP 443 on the same edge."""
    host, sep, port = str(endpoint or "").rpartition(":")
    if not sep or not host or not port.isdigit():
        return 0
    ports = [443]
    if port.isdigit() and int(port) != 443:
        ports.append(int(port))
    for probe_port in ports:
        started = time.perf_counter()
        try:
            with socket.create_connection((host, probe_port), timeout=timeout):
                pass
        except OSError:
            continue
        return max(1, int((time.perf_counter() - started) * 1000))
    return 0


def _probe_endpoints(endpoints: list[str], timeout: float = 1.2) -> list[dict]:
    """Probe several endpoints concurrently and return them in their original order."""
    items = [str(ep) for ep in endpoints if ep]

    def probe(ep: str) -> dict:
        ms = _tcp_latency(ep, timeout=timeout)
        return {"endpoint": ep, "latency": int(ms) if ms else 0, "ok": bool(ms)}

    if not items:
        return []
    workers = min(8, len(items))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="openhop-probe") as pool:
        return list(pool.map(probe, items))


def _clipboard_set(text: str) -> bool:
    """Put Unicode text on the Windows clipboard via user32/kernel32 (no console codec)."""
    if os.name != "nt":
        return False
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        user32.OpenClipboard.argtypes = [ctypes.c_void_p]
        user32.OpenClipboard.restype = ctypes.c_int
        user32.EmptyClipboard.restype = ctypes.c_int
        user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
        user32.SetClipboardData.restype = ctypes.c_void_p
        user32.CloseClipboard.restype = ctypes.c_int
        kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
        kernel32.GlobalAlloc.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalUnlock.restype = ctypes.c_int
        kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
        kernel32.GlobalFree.restype = ctypes.c_void_p
        data = (str(text) + "\0").encode("utf-16-le")
        opened = False
        for _ in range(8):
            if user32.OpenClipboard(None):
                opened = True
                break
            time.sleep(0.02)
        if not opened:
            return False
        handle = None
        try:
            user32.EmptyClipboard()
            handle = kernel32.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
            if not handle:
                return False
            ptr = kernel32.GlobalLock(handle)
            if not ptr:
                return False
            try:
                ctypes.memmove(ptr, data, len(data))
            finally:
                kernel32.GlobalUnlock(handle)
            if not user32.SetClipboardData(13, handle):  # CF_UNICODETEXT
                return False
            handle = None  # clipboard now owns the block
            return True
        finally:
            user32.CloseClipboard()
            if handle:
                try:
                    kernel32.GlobalFree(handle)
                except Exception:
                    pass
    except Exception:
        return False


def _as_bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _clean_text(value: object, limit: int = 8000) -> str:
    text = str(value or "")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]+", " ", text)
    return text.strip()[:limit]


def _safe_url(value: object, allow_http: bool = False) -> str:
    raw = str(value or "").strip()
    if not raw or len(raw) > 2048 or any(ch.isspace() for ch in raw):
        return ""
    try:
        parsed = urlparse(raw)
    except ValueError:
        return ""
    schemes = ("https", "http") if allow_http else ("https",)
    if parsed.scheme.lower() not in schemes or not parsed.netloc:
        return ""
    if parsed.username or parsed.password:
        return ""
    return raw


# ---------------------------------------------------------------------------
# Custom window frame (HTML title bar drives the native window)
# ---------------------------------------------------------------------------
class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", _RECT), ("rcWork", _RECT), ("dwFlags", ctypes.c_ulong)]


_user32 = ctypes.WinDLL("user32") if sys.platform == "win32" else None
if _user32 is not None:
    _user32.MonitorFromWindow.restype = ctypes.c_void_p
    _user32.MonitorFromWindow.argtypes = (ctypes.c_void_p, ctypes.c_ulong)
    _user32.GetMonitorInfoW.argtypes = (ctypes.c_void_p, ctypes.POINTER(_MONITORINFO))
    _user32.SetWindowPos.argtypes = (
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint,
    )
    _user32.GetWindowRect.argtypes = (ctypes.c_void_p, ctypes.POINTER(_RECT))


def _find_hwnd() -> int:
    if _user32 is None:
        return 0
    found: list[int] = []
    proc_t = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def _cb(hwnd, _lparam):
        try:
            window = ctypes.c_void_p(hwnd)
            n = _user32.GetWindowTextLengthW(window)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                _user32.GetWindowTextW(window, buf, len(buf))
                if buf.value != WINDOW_TITLE:
                    return True
                native_class = ctypes.create_unicode_buffer(256)
                _user32.GetClassNameW(window, native_class, len(native_class))
                if not native_class.value.startswith("WindowsForms10.Window."):
                    return True
                pid = ctypes.c_ulong()
                _user32.GetWindowThreadProcessId(window, ctypes.byref(pid))
                if pid.value == os.getpid():
                    found.append(int(hwnd))
        except Exception:
            pass
        return True

    try:
        _user32.EnumWindows(proc_t(_cb), 0)
    except Exception:
        pass
    return found[0] if found else 0


def _win_rect(hwnd: int) -> tuple[int, int, int, int]:
    r = _RECT()
    _user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def _cursor_pos() -> tuple[int, int]:
    p = _POINT()
    _user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def _work_area(hwnd: int) -> tuple[int, int, int, int]:
    mon = _user32.MonitorFromWindow(ctypes.c_void_p(hwnd), 2)
    mi = _MONITORINFO()
    mi.cbSize = ctypes.sizeof(_MONITORINFO)
    _user32.GetMonitorInfoW(mon, ctypes.byref(mi))
    w = mi.rcWork
    return w.left, w.top, w.right, w.bottom


def _dpi_scale(hwnd: int) -> float:
    try:
        return max(1.0, _user32.GetDpiForWindow(ctypes.c_void_p(hwnd)) / 96.0)
    except Exception:
        return 1.0


def _set_bounds(hwnd: int, x: int, y: int, w: int, h: int) -> None:
    _user32.SetWindowPos(ctypes.c_void_p(hwnd), None, int(x), int(y), int(w), int(h), 0x0004 | 0x0010)


def _set_corners(hwnd: int, rounded: bool) -> None:
    try:
        val = ctypes.c_int(2 if rounded else 1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd), ctypes.c_uint(33), ctypes.byref(val), ctypes.sizeof(val)
        )
    except Exception:
        pass


def _enable_dark_titlebar() -> None:
    if _user32 is None:
        return
    try:
        hwnd = _find_hwnd()
        if not hwnd:
            return
        try:
            GWL_STYLE, WS_MINIMIZEBOX, WS_SYSMENU = -16, 0x00020000, 0x00080000
            style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_STYLE)
            ctypes.windll.user32.SetWindowLongW(hwnd, GWL_STYLE, style | WS_MINIMIZEBOX | WS_SYSMENU)
            _set_corners(hwnd, True)
        except Exception:
            pass
        val = ctypes.c_int(1)
        for attr in (20, 19):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd), ctypes.c_uint(attr), ctypes.byref(val), ctypes.sizeof(val)
            )
    except Exception:
        pass


class _WindowFrame:
    def __init__(self) -> None:
        self._hwnd = 0
        self._maximized = False
        self._restore_rect: tuple[int, int, int, int] | None = None
        self._drag: dict | None = None
        self._lock = threading.Lock()

    def hwnd(self) -> int:
        if _user32 is None:
            return 0
        if not self._hwnd or not _user32.IsWindow(ctypes.c_void_p(self._hwnd)):
            self._hwnd = _find_hwnd()
        return self._hwnd

    def minimize(self) -> dict:
        hwnd = self.hwnd()
        if hwnd:
            _user32.ShowWindow(ctypes.c_void_p(hwnd), 6)
        return {"maximized": self._maximized}

    def _maximize(self, hwnd: int) -> None:
        self._restore_rect = _win_rect(hwnd)
        l, t, r, b = _work_area(hwnd)
        _set_corners(hwnd, False)
        _set_bounds(hwnd, l, t, r - l, b - t)
        self._maximized = True

    def _restore(self, hwnd: int) -> None:
        if self._restore_rect:
            l, t, r, b = self._restore_rect
            _set_bounds(hwnd, l, t, r - l, b - t)
        _set_corners(hwnd, True)
        self._maximized = False

    def toggle_maximize(self) -> dict:
        hwnd = self.hwnd()
        if not hwnd:
            return {"maximized": self._maximized}
        with self._lock:
            if self._maximized:
                self._restore(hwnd)
            else:
                self._maximize(hwnd)
        return {"maximized": self._maximized}

    def begin(self, kind: str) -> dict:
        hwnd = self.hwnd()
        if not hwnd:
            return {"maximized": self._maximized}
        with self._lock:
            cx, cy = _cursor_pos()
            rect = _win_rect(hwnd)
            if kind == "move" and self._maximized:
                rl, rt, rr, rb = self._restore_rect or (rect[0], rect[1], rect[0] + 1180, rect[1] + 680)
                w, h = rr - rl, rb - rt
                frac = (cx - rect[0]) / max(1, rect[2] - rect[0])
                nx, ny = cx - int(w * frac), cy - int(20 * _dpi_scale(hwnd))
                _set_corners(hwnd, True)
                _set_bounds(hwnd, nx, ny, w, h)
                self._maximized = False
                rect = (nx, ny, nx + w, ny + h)
            elif self._maximized:
                return {"maximized": True}
            self._drag = {"kind": kind, "cursor": (cx, cy), "rect": rect}
        return {"maximized": self._maximized}

    def step(self) -> None:
        d = self._drag
        if not d:
            return
        hwnd = self.hwnd()
        if not hwnd:
            return
        cx, cy = _cursor_pos()
        dx, dy = cx - d["cursor"][0], cy - d["cursor"][1]
        l, t, r, b = d["rect"]
        kind = d["kind"]
        if kind == "move":
            _set_bounds(hwnd, l + dx, t + dy, r - l, b - t)
            return
        s = _dpi_scale(hwnd)
        min_w, min_h = int(MIN_W * s), int(MIN_H * s)
        nl, nt, nr, nb = l, t, r, b
        if "e" in kind:
            nr = max(r + dx, l + min_w)
        if "w" in kind:
            nl = min(l + dx, r - min_w)
        if "s" in kind:
            nb = max(b + dy, t + min_h)
        if "n" in kind:
            nt = min(t + dy, b - min_h)
        _set_bounds(hwnd, nl, nt, nr - nl, nb - nt)

    def end(self) -> dict:
        d, self._drag = self._drag, None
        hwnd = self.hwnd()
        if d and d["kind"] == "move" and hwnd:
            _, cy = _cursor_pos()
            if cy <= _work_area(hwnd)[1] + 2:
                with self._lock:
                    self._maximize(hwnd)
        return {"maximized": self._maximized}


# ---------------------------------------------------------------------------
# API exposed to openhop's HTML
# ---------------------------------------------------------------------------
APP_SETTING_DEFAULTS = {
    "close_to_tray": False,
    "start_with_windows": False,
    "notify_problems": True,
    "notify_hops": True,
    "notify_updates": True,
    "desktop_brand": True,
    "hide_limit_banner": True,
    "opencode_extras": False,
    "auto_update": False,
    "share_usage": True,
    "auto_tor": False,
    "turbo": True,
    "new_chat_on_limit": False,
    "notify_limits": True,
    "plan_override": "auto",
    "usage_refresh_seconds": 60,
    "language": "auto",
    "theme": themes.DEFAULT_ID,
}

EDGE_POOL = ["2606:4700:30::ac43:a082", "2606:4700:30::6812:2c5b"]
UPDATE_REPO_DEFAULT = "kevindepro10-cool/kevinhop"
UPDATE_CHECK_INTERVAL = 300.0  # seconds between background checks


def _update_repo() -> str:
    return (os.environ.get("KEVIN_HOP_UPDATE_REPO") or UPDATE_REPO_DEFAULT).strip() or UPDATE_REPO_DEFAULT


def _update_api_url() -> str:
    override = (os.environ.get("KEVIN_HOP_UPDATE_URL") or "").strip()
    if override:
        return override
    return f"https://api.github.com/repos/{_update_repo()}/releases/latest"


def _version_key(value: Any) -> tuple[int, ...]:
    parts = re.findall(r"\d+", str(value or ""))
    if not parts:
        return (0,)
    return tuple(int(p) for p in parts[:4])


def _is_newer_version(latest: Any, current: Any) -> bool:
    a = list(_version_key(latest))
    b = list(_version_key(current))
    n = max(len(a), len(b))
    a.extend([0] * (n - len(a)))
    b.extend([0] * (n - len(b)))
    return tuple(a) > tuple(b)


def _pick_installer_asset(assets: Any) -> dict | None:
    if not isinstance(assets, list):
        return None
    candidates = [
        a for a in assets
        if isinstance(a, dict)
        and str(a.get("name") or "").lower().endswith(".exe")
        and str(a.get("browser_download_url") or "").strip()
    ]
    if not candidates:
        return None

    def score(asset: dict) -> tuple[int, int]:
        name = str(asset.get("name") or "").lower()
        rank = 2 if ("setup" in name or "installer" in name) else 1 if "kevin" in name else 0
        try:
            size = int(asset.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        return rank, size

    return max(candidates, key=score)


def _fetch_latest_release(timeout: float = 6.0) -> dict:
    url = _update_api_url()
    req = urllib_request.Request(
        url,
        headers={
            "User-Agent": f"kevin-hop/{APP_VERSION}",
            "Accept": "application/vnd.github+json",
        },
    )
    with urllib_request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(2 * 1024 * 1024)
    data = json.loads(raw.decode("utf-8", "replace"))
    if not isinstance(data, dict):
        raise ValueError("Unexpected update response")
    tag = str(data.get("tag_name") or data.get("name") or "").strip()
    latest = tag.lstrip("vV").strip() or APP_VERSION
    asset = _pick_installer_asset(data.get("assets"))
    return {
        "latest": latest,
        "available": _is_newer_version(latest, APP_VERSION),
        "asset_url": str(asset.get("browser_download_url") or "") if asset else "",
        "asset_name": str(asset.get("name") or "") if asset else "",
        "asset_size": int(asset.get("size") or 0) if asset else 0,
        "release_url": str(data.get("html_url") or ""),
        "notes": str(data.get("body") or "")[:4000],
        "published_at": str(data.get("published_at") or ""),
        "error": "",
    }


def _native_update_prompt(latest: str, current: str) -> bool:
    """Ask via a native Windows dialog whether to install the new version."""
    if os.name != "nt":
        return False
    if os.environ.get("KEVIN_HOP_NO_UPDATE_PROMPT") == "1":
        return False
    text = (
        "Neues Update verfügbar!\n\n"
        f"kevin hop {latest} ist verfügbar (installiert: {current}).\n\n"
        "Möchten Sie das Update jetzt installieren?"
    )
    try:
        user32 = ctypes.windll.user32
        user32.MessageBoxW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint]
        user32.MessageBoxW.restype = ctypes.c_int
        result = user32.MessageBoxW(None, text, "kevin hop - Update", 0x4 | 0x20 | 0x10000 | 0x40000)
        return result == 6  # IDYES
    except Exception:
        return False


class Api:
    def __init__(self, engine) -> None:
        self._engine = engine
        self._window = None
        self._is_admin = _is_admin()
        self._frame = _WindowFrame()
        self._lock = threading.RLock()
        self._quitting = False
        self._stop = threading.Event()
        self._force_egress = threading.Event()
        self._hop_busy_until = 0.0

        self._warp_state = engine.warp_state or "unknown"
        self._egress_ip = engine.address if engine.address not in ("", "-") else ""
        self._egress_flag = "on" if self._egress_ip else ""
        self._burned_ip = ""
        self._last_burned_ip = ""
        self._checking_egress = True
        self._egress_failed = False
        self._port_open = False
        self._last_egress = 0.0

        self._token_cache: tuple[float, str, float, dict] | None = None
        self._db_cache: tuple[float, str, float, dict] | None = None
        self._notif_health: str | None = None
        self._notif_ip: str = ""
        self._notif_limit_at: float = 0.0
        self._notif_limit_kind: str = ""
        self._notif_limit_active: bool = False
        self._notif_update_ready: bool = False
        self._update_lock = threading.Lock()
        self._update_checking = False
        self._update_downloading = False
        self._update_prompted = ""
        self._update_notified = ""
        self._update_info: dict = {
            "latest": APP_VERSION,
            "available": False,
            "asset_url": "",
            "asset_name": "",
            "asset_size": 0,
            "release_url": "",
            "notes": "",
            "published_at": "",
            "checked_at": 0.0,
            "error": "",
        }

        self._settings_path = config.config_dir() / "app_settings.json"
        self._state_path = config.config_dir() / "webui_state.json"
        self._persist = self._load_persist()
        prefs = self._persist.get("prefs") if isinstance(self._persist.get("prefs"), dict) else {}
        self._prefs: dict = dict(prefs)
        saved_custom = self._persist.get("custom_themes")
        if not isinstance(saved_custom, list):
            saved_custom = self._prefs.get("custom_themes") if isinstance(self._prefs.get("custom_themes"), list) else []
        themes.set_custom(saved_custom)
        self._settings = self._load_settings()
        self._settings["new_chat_on_limit"] = False
        self._settings["hide_limit_banner"] = False
        self._engine.banner_on = False
        cfg_override = self._engine.plan.override
        saved_override = plan_mod.normalize_override(self._settings.get("plan_override", "auto"))
        if cfg_override != "auto":
            self._settings["plan_override"] = cfg_override
        elif saved_override != "auto":
            self._engine.set_plan_override(saved_override)
            self._settings["plan_override"] = saved_override
        else:
            self._settings["plan_override"] = "auto"
        try:
            secs = int(float(self._settings.get("usage_refresh_seconds", 60)))
        except (TypeError, ValueError):
            secs = 60
        self._settings["usage_refresh_seconds"] = self._engine.plan.set_refresh_seconds(secs)
        self._theme = themes.normalize(self._settings.get("theme"))
        self._settings["theme"] = self._theme
        try:
            meta = themes.get(self._theme)
            self._engine.set_theme(meta["c1"], meta["c2"])
        except Exception:
            _log("theme sync failed:\n" + traceback.format_exc())

        persisted_hops = int(self._persist.get("hops", 0) or 0)
        self._total_hops = max(persisted_hops, int(engine.hops))
        self._last_engine_hops = int(engine.hops)
        self._last_hop = float(self._persist.get("last_hop", 0) or 0)
        if self._total_hops > 0 and self._last_hop <= 0:
            self._last_hop = time.time()
        self._blacklist = [str(x) for x in self._persist.get("blacklist", []) if x][-200:]
        used = self._persist.get("used_ips") if isinstance(self._persist.get("used_ips"), dict) else {}
        self._used_ips = {
            "tried_today": int(used.get("tried_today", 0) or 0),
            "used_up": int(used.get("used_up", 0) or 0),
        }
        self._day = str(self._persist.get("today") or "") or time.strftime("%Y-%m-%d")
        self._burned_total = int(self._persist.get("burned_total", 0) or 0)
        self._reported_today = int(self._persist.get("reported_today", 0) or 0)
        self._reported_total = int(self._persist.get("reported_total", 0) or 0)
        self._last_sync = float(self._persist.get("last_sync", 0) or 0) or time.time()

        pool_raw = self._prefs.get("edge_pool")
        pool = [str(x) for x in pool_raw if str(x) in EDGE_POOL] if isinstance(pool_raw, list) else []
        for ep in EDGE_POOL:
            if ep not in pool:
                pool.append(ep)
        self._edge_pool = pool or list(EDGE_POOL)
        override = str(self._prefs.get("edge_override", "auto"))
        self._edge_override = override if override == "auto" or override in self._edge_pool else "auto"
        self._desktop_service_wired = bool(self._prefs.get("desktop_service_wired", True))
        self._keeper_on = bool(self._prefs.get("keeper_on", True))
        self._guard_on = False  # automatic IP rotation on limits is intentionally off
        self._strict = bool(self._prefs.get("strict", False))
        self._firewall = bool(self._prefs.get("firewall", False))
        self._auto_resume = bool(
            self._prefs.get("auto_resume", self._engine.cfg.get("compress", {}).get("auto_continue", True))
        )
        self._egress_mode = "warp"
        self._warp_scope = "isolated"

        self._roll_day_locked(time.time())
        if self._total_hops > persisted_hops:
            self._save_persist_locked()

        self._last_report = ("", 0.0)
        self._usage_cache: tuple[float, str, float, dict] | None = None
        self._report_files: list[dict] = []
        self._report_sending = False
        self._last_report_sent = float(self._prefs.get("last_report_sent", 0) or 0)
        self._rank_link_code: tuple[str, float] | None = None
        self._vpn_scan_cache: tuple[float, dict] | None = None
        self._endpoint_cache: tuple[float, list[dict]] | None = None
        self._clean_endpoint = str(self._prefs.get("clean_endpoint", "") or "")

        threading.Thread(target=self._warp_loop, name="openhop-warp", daemon=True).start()
        threading.Thread(target=self._stats_loop, name="openhop-stats", daemon=True).start()
        threading.Thread(target=self._plan_loop, name="kevin-hop-plan", daemon=True).start()
        if os.environ.get("KEVIN_HOP_DISABLE_UPDATE") != "1":
            threading.Thread(target=self._update_loop, name="kevin-hop-updater", daemon=True).start()

    # ---- settings / persistence ----------------------------------------
    def _load_settings(self) -> dict:
        data = dict(APP_SETTING_DEFAULTS)
        try:
            raw = json.loads(self._settings_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                data.update(raw)
        except (OSError, ValueError):
            pass
        data["theme"] = str(data.get("theme") or themes.DEFAULT_ID).strip().lower()
        data["hide_limit_banner"] = bool(self._engine.banner_on)
        return data

    def _save_settings(self) -> None:
        try:
            self._settings_path.parent.mkdir(parents=True, exist_ok=True)
            self._settings_path.write_text(json.dumps(self._settings, indent=2), encoding="utf-8")
        except OSError:
            pass

    def _load_persist(self) -> dict:
        try:
            raw = json.loads(self._state_path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except (OSError, ValueError):
            return {}

    def _persist_payload_locked(self) -> dict:
        return {
            "hops": self._total_hops,
            "last_hop": self._last_hop,
            "blacklist": self._blacklist[-200:],
            "used_ips": {
                "tried_today": int(self._used_ips.get("tried_today", 0)),
                "used_up": int(self._used_ips.get("used_up", 0)),
            },
            "today": self._day,
            "burned_total": int(self._burned_total),
            "reported_today": int(self._reported_today),
            "reported_total": int(self._reported_total),
            "last_sync": float(self._last_sync),
            "prefs": dict(self._prefs),
            "custom_themes": themes.custom_records(),
        }

    def _save_persist_locked(self) -> None:
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            self._state_path.write_text(
                json.dumps(self._persist_payload_locked(), indent=2), encoding="utf-8"
            )
        except OSError:
            pass

    def _save_persist(self) -> None:
        with self._lock:
            self._save_persist_locked()

    def _save_prefs(self) -> None:
        with self._lock:
            self._prefs.update(
                {
                    "edge_override": self._edge_override,
                    "desktop_service_wired": bool(self._desktop_service_wired),
                    "keeper_on": bool(self._keeper_on),
                    "guard_on": bool(self._guard_on),
                    "strict": bool(self._strict),
                    "firewall": bool(self._firewall),
                    "auto_resume": bool(self._auto_resume),
                }
            )
            self._save_persist_locked()

    def _roll_day_locked(self, now: float) -> None:
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        if day != self._day:
            self._day = day
            self._used_ips = {"tried_today": 0, "used_up": 0}
            self._reported_today = 0
            self._save_persist_locked()

    def _ui_lang(self) -> str:
        return "es" if self._settings.get("language") == "es" else "en"

    def _token_stats(self) -> dict:
        now = time.time()
        db_path, stamp = _opencode_db_stamp()
        with self._lock:
            c = self._token_cache
            if c and c[1] == db_path and c[2] == stamp and now - c[0] < TOKEN_CACHE_SECONDS:
                return dict(c[3])
        stats = _read_token_stats()
        with self._lock:
            self._token_cache = (now, db_path, stamp, stats)
        return dict(stats)

    def _db_counts(self) -> dict:
        now = time.time()
        db_path, stamp = _opencode_db_stamp()
        with self._lock:
            c = self._db_cache
            if c and c[1] == db_path and c[2] == stamp and now - c[0] < TOKEN_CACHE_SECONDS:
                return dict(c[3])
        counts = _read_db_counts()
        with self._lock:
            self._db_cache = (now, db_path, stamp, counts)
        return dict(counts)

    def _usage(self) -> dict:
        now = time.time()
        db_path, stamp = _opencode_db_stamp()
        with self._lock:
            c = self._usage_cache
            if c and c[1] == db_path and c[2] == stamp and now - c[0] < TOKEN_CACHE_SECONDS:
                return c[3]
        usage = _read_opencode_usage()
        with self._lock:
            self._usage_cache = (now, db_path, stamp, usage)
        return usage

    def _clean_endpoints_list(self) -> list[str]:
        chosen = self._clean_endpoint
        items = list(CLEAN_ENDPOINTS)
        if chosen:
            if chosen in items:
                items.remove(chosen)
            items.insert(0, chosen)
        return items

    # ---- background refreshes ------------------------------------------
    def _warp_loop(self) -> None:
        while not self._stop.is_set():
            try:
                available = self._engine.warp.available()
                state = self._engine.warp.status() if available else "missing"
                port = warp.port_open(self._engine.warp.proxy_port) if available else False
                ip, flag = "", ""
                if state == "connected" and port:
                    ip, flag = warp.egress(self._engine.warp.proxy_port)
                with self._lock:
                    self._warp_state = state
                    self._port_open = bool(port)
                    if ip:
                        old_ip = self._egress_ip
                        if old_ip and ip != old_ip:
                            # The address we just left is the one that got burned.
                            # If a hop was already accounted for before this poll saw
                            # the new address, don't leave old_ip behind as a stale burn.
                            if old_ip != self._last_burned_ip:
                                self._burned_ip = old_ip
                        self._egress_ip = ip
                        self._egress_flag = flag or "on"
                        self._egress_failed = False
                    elif state != "connected":
                        self._egress_failed = False
                    elif self._egress_ip:
                        # Keep the last known address while the tunnel re-negotiates.
                        pass
                    else:
                        self._egress_failed = True
                    self._checking_egress = False
                    self._last_egress = time.time()
            except Exception:
                _log("warp refresh failed:\n" + traceback.format_exc())
            self._force_egress.wait(4.0)
            self._force_egress.clear()

    def _stats_loop(self) -> None:
        while not self._stop.wait(1.0):
            try:
                self._sync_hops()
            except Exception:
                _log("stats refresh failed:\n" + traceback.format_exc())

    def _plan_loop(self) -> None:
        while not self._stop.is_set():
            try:
                self._engine.plan.refresh()
            except Exception:
                _log("plan refresh failed:\n" + traceback.format_exc())
            interval = max(15.0, float(self._engine.plan.refresh_seconds or 60))
            if self._stop.wait(interval):
                break

    def _record_hops_locked(self, diff: int) -> None:
        if diff <= 0:
            return
        now = time.time()
        self._roll_day_locked(now)
        self._total_hops += diff
        self._last_hop = now
        self._last_sync = now
        self._used_ips["tried_today"] = int(self._used_ips.get("tried_today", 0)) + diff
        self._used_ips["used_up"] = int(self._used_ips.get("used_up", 0)) + diff
        self._burned_total += diff
        burned = self._burned_ip or self._egress_ip
        prefix = _normalize_v6_64(burned)
        self._burned_ip = ""
        if burned:
            self._last_burned_ip = burned
        if prefix and prefix not in self._blacklist:
            self._blacklist.append(prefix)
            if len(self._blacklist) > 200:
                self._blacklist = self._blacklist[-200:]
            self._reported_today += 1
            self._reported_total += 1
        self._save_persist_locked()

    def _sync_hops(self) -> None:
        with self._lock:
            current = int(self._engine.hops)
            diff = current - self._last_engine_hops
            if diff > 0:
                self._last_engine_hops = current
                self._record_hops_locked(diff)
                self._force_egress.set()

    # ---- state ----------------------------------------------------------
    @staticmethod
    def _limit_detail(limit: dict, plan_state: dict | None = None) -> str:
        kind = str(limit.get("kind") or "unknown")
        reset_at = float(limit.get("resets_at") or 0)
        reset_txt = ""
        if reset_at > time.time():
            reset_txt = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(reset_at))
        if kind == "free_limit":
            when = f" around {reset_txt}" if reset_txt else ""
            return (
                "OpenCode's free usage limit was reached. Wait for the daily reset"
                f"{when}, switch to another option OpenCode offers, or use a free model when available. "
                "kevin hop does not rotate IPs to bypass limits."
            )
        if kind == "go_usage":
            when = f" ({reset_txt})" if reset_txt else ""
            return (
                "Your OpenCode Go usage limit was reached. Wait for the reset"
                f"{when}, switch to a free model, or enable 'Use balance' in OpenCode. "
                "kevin hop does not rotate IPs to bypass limits."
            )
        if kind == "rate_limit":
            return (
                "OpenCode reported a rate limit (HTTP 429). Wait a moment and try again. "
                "kevin hop does not rotate IPs to bypass limits."
            )
        if kind == "quota":
            when = f" Reset: {reset_txt}." if reset_txt else ""
            return (
                "OpenCode reported an exhausted quota or balance. Check your plan or balance in OpenCode."
                f"{when} kevin hop does not rotate IPs to bypass limits."
            )
        return (
            "OpenCode reported a limit. Check OpenCode for the reset time or switch options. "
            "kevin hop does not rotate IPs to bypass limits."
        )

    def _health(self, snap: dict, warp_state: str) -> dict:
        running = bool(snap.get("running"))
        level = str(snap.get("level") or "")
        status = str(snap.get("status") or "").lower()
        plan_state = snap.get("plan") if isinstance(snap.get("plan"), dict) else {}
        limit = plan_state.get("limit") if isinstance(plan_state.get("limit"), dict) else {}
        if not running:
            return {
                "status": "off",
                "title": "kevin hop is off",
                "sub": "OpenCode uses your normal connection. Plan and limits are still shown honestly; "
                       "automatic IP rotation on limits is off. Turn kevin hop on with the switch at the top.",
                "issues": [],
            }
        if "neue ip" in status or ("hop" in status and level == "busy"):
            return {
                "status": "busy",
                "title": "Getting a new IP…",
                "sub": "This was started manually. OpenCode keeps running and no limit handling is triggered.",
                "issues": [],
            }
        if "komprim" in status or "banner" in status:
            return {
                "status": "busy",
                "title": "Compacting the chat…",
                "sub": "This was started manually. No IP rotation is triggered by limits.",
                "issues": [],
            }
        if limit.get("active"):
            kind = str(limit.get("kind") or "unknown")
            title = {
                "free_limit": "Free limit reached",
                "go_usage": "Go usage limit reached",
                "rate_limit": "Rate limited by OpenCode",
                "quota": "Quota reached",
            }.get(kind, "OpenCode limit reached")
            return {
                "status": "warn",
                "title": title,
                "sub": self._limit_detail(limit, plan_state),
                "issues": [],
            }
        issues: list[dict] = []
        if warp_state != "connected":
            missing = warp_state == "missing"
            issues.append({
                "level": "warn",
                "title": "Cloudflare WARP isn't installed" if missing else "WARP isn't connected",
                "detail": (
                    "The warp-cli tool wasn't found. Install Cloudflare WARP if you want to route OpenCode "
                    "through WARP or hop manually."
                    if missing
                    else "Cloudflare WARP is not connected. OpenCode can still work directly, but manual "
                         "hops need WARP connected."
                ),
                "fix": "repair_warp",
                "fix_label": "Repair" if missing else "Connect",
            })
        if issues:
            return {
                "status": "warn",
                "title": "Working, with warnings",
                "sub": "OpenCode works, but WARP is not connected for routing or manual hops.",
                "issues": issues,
            }
        if level == "bad":
            return {
                "status": "bad",
                "title": "OpenCode needs attention",
                "sub": "Fix the problem below and OpenCode will work again.",
                "issues": [
                    {
                        "level": "bad",
                        "title": "The last action failed",
                        "detail": str(snap.get("status") or "The background watcher hit an error."),
                        "fix": "repair_warp",
                        "fix_label": "Repair",
                    }
                ],
            }
        plan_id = str(plan_state.get("plan") or "unknown")
        label = str(plan_state.get("label") or "Unknown")
        if plan_id in plan_mod.PAID_PLANS:
            sub = (
                f"{label} detected. Usage is checked through the official API when available. "
                "Automatic IP rotation on limits is off."
            )
        elif plan_id == "free":
            sub = (
                "Free plan detected. Limits are reported honestly; automatic IP rotation on limits is off. "
                "You can still hop manually."
            )
        else:
            sub = (
                "Plan not detected yet. Limits are reported honestly; automatic IP rotation on limits is off. "
                "Pick your plan in the Plan card if needed."
            )
        return {
            "status": "ok",
            "title": "Everything is working",
            "sub": sub,
            "issues": [],
        }

    def _turbo_state(self) -> dict:
        enabled = bool(self._settings.get("turbo", True))
        with self._lock:
            synced = int(self._last_sync or time.time())
            skipped_total = int(self._burned_total)
            reported_total = int(self._reported_total)
            if not enabled:
                return {
                    "enabled": False,
                    "state": "off",
                    "listed": 0,
                    "skipped_today": 0,
                    "reported_today": 0,
                    "skipped_total": skipped_total,
                    "reported_total": reported_total,
                    "synced": synced,
                    "last_ok": synced,
                }
            return {
                "enabled": True,
                "state": "on",
                "listed": len(self._blacklist),
                "skipped_today": int(self._used_ips.get("used_up", 0)),
                "reported_today": int(self._reported_today),
                "skipped_total": skipped_total,
                "reported_total": reported_total,
                "synced": synced,
                "last_ok": synced,
            }

    def get_state(self, force_egress: bool = False) -> dict:
        if force_egress:
            self._force_egress.set()
        self._sync_hops()
        snap = self._engine.snapshot()
        with self._lock:
            self._roll_day_locked(time.time())
            warp_state = self._warp_state
            egress_ip = self._egress_ip
            egress_flag = self._egress_flag
            checking = self._checking_egress
            failed = self._egress_failed
            port_open = self._port_open
            turbo = self._turbo_state()
            total_hops = self._total_hops
            last_hop = self._last_hop
            blacklist = list(self._blacklist)
            used_ips = dict(self._used_ips)
            used_ips["back_at"] = _next_daily_reset() if used_ips.get("used_up") else 0
        running = bool(snap.get("running"))
        plan_state = snap.get("plan") if isinstance(snap.get("plan"), dict) else self._engine.plan.state()
        db = self._db_counts()
        connected = warp_state == "connected"
        is_cf = _is_cloudflare(egress_ip)
        prefix = _normalize_v6_64(egress_ip)
        adapter = "CloudflareWARP" if connected else ""
        health = self._health(snap, warp_state)
        self._detect_notifications(health, not running, egress_ip or prefix, plan_state)
        status = str(snap.get("status") or "")
        rotating = bool(snap.get("level") == "busy" and ("neue ip" in status.lower() or "hop" in status.lower()))
        services = {
            "is_admin": bool(self._is_admin),
            "keeper_running": running and self._keeper_on,
            "guard_running": False,
            "proxy_listening": bool(port_open),
            "firewall_installed": self._firewall,
            "keeper_task": running and self._keeper_on,
            "guard_task": False,
            "auto_resume": self._auto_resume,
            "turbo": turbo,
        }
        lane = {
            "pinned_edge": self._edge_pool[0] if self._edge_pool else "",
            "edge_override": self._edge_override,
            "edge_pool": list(self._edge_pool),
            "desktop_service_wired": bool(running and self._desktop_service_wired),
            "strict_mode": self._strict,
            "path_wired": bool(running),
        }
        logs = {
            "guard": list(snap.get("lines") or [])[-160:],
            "keeper": [f"watcher {'running' if running else 'stopped'} · warp={warp_state}"],
            "opencode": [],
        }
        egress = {
            "mode": self._egress_mode,
            "warp_scope": self._warp_scope,
            "auto_tor_until": 0,
            "tor_active": False,
            "tor_running": False,
            "tor_target": "Not running",
            "custom_proxy": "",
            "custom_protocol": "socks5",
            "custom_type": "socks5",
            "custom_valid": False,
            "custom_pool_count": 0,
            "custom_node": "",
            "custom_current_node": "",
            "clean_endpoints": self._clean_endpoints_list(),
            "vpn_id": "",
            "vpn_name": "",
            "vpn_connected": False,
            "vpn_ip": "",
            "vpn_auto": False,
            "vpn_wait": None,
        }
        return {
            "version": APP_VERSION,
            "off": not running,
            "health": health,
            "recent_errors": [],
            "warp": {
                "mode": "WarpProxy" if self._warp_scope == "isolated" else "WarpTun",
                "rotating": rotating,
                "connected": connected,
                "is_cf": is_cf,
                "adapter_v6": adapter,
                "egress_v6": egress_ip,
                "egress_prefix": prefix,
                "checking_egress": bool(checking and not egress_ip),
                "egress_failed": bool(failed and not egress_ip),
                "warp_flag": egress_flag,
            },
            "services": services,
            "lane": lane,
            "stats": {
                "hops": total_hops,
                "db": db,
                "blacklist_count": len(blacklist),
                "last_hop": last_hop,
                "blacklist": blacklist,
                "used_ips": used_ips,
            },
            "logs": logs,
            "egress": egress,
            "plan": plan_state,
        }

    # ---- native Windows notifications (bottom-right of the screen) --------
    def _native_toast_async(self, title: str, body: str) -> None:
        try:
            threading.Thread(target=_notify_windows, args=(title, body), daemon=True).start()
        except Exception:
            pass

    def _detect_notifications(self, health: dict, off: bool, ip: str, plan_state: dict | None = None) -> None:
        """Turn state transitions (problem, new IP, plan limit) into native screen notifications."""
        toasts: list[tuple[str, str]] = []
        with self._lock:
            h = health if isinstance(health, dict) else {}
            status = str(h.get("status") or "")
            if self._notif_health is None:
                self._notif_health = status
            elif status != self._notif_health:
                prev = self._notif_health
                self._notif_health = status
                if status == "bad" and prev != "bad" and not off and bool(self._settings.get("notify_problems", True)):
                    title = str(h.get("title") or "OpenCode needs attention")
                    sub = str(h.get("sub") or "OpenCode is not working properly right now.")
                    toasts.append(("kevin hop", f"{title}: {sub}"))
            clean_ip = str(ip or "").strip()
            if clean_ip:
                if not self._notif_ip:
                    self._notif_ip = clean_ip
                elif clean_ip != self._notif_ip:
                    self._notif_ip = clean_ip
                    if not off and bool(self._settings.get("notify_hops", True)):
                        toasts.append(("kevin hop", f"New IP: {clean_ip}"))
            plan = plan_state if isinstance(plan_state, dict) else {}
            limit = plan.get("limit") if isinstance(plan.get("limit"), dict) else {}
            active = bool(limit.get("active"))
            at = float(limit.get("at") or 0)
            kind = str(limit.get("kind") or "")
            if active:
                if not self._notif_limit_active or at != self._notif_limit_at or kind != self._notif_limit_kind:
                    self._notif_limit_active = True
                    self._notif_limit_at = at
                    self._notif_limit_kind = kind
                    if not off and bool(self._settings.get("notify_limits", True)):
                        titles = {
                            "free_limit": "Free limit reached",
                            "go_usage": "Go usage limit reached",
                            "rate_limit": "Rate limited by OpenCode",
                            "quota": "Quota reached",
                        }
                        title = titles.get(kind, "OpenCode limit reached")
                        body = self._limit_detail(limit, plan)
                        toasts.append(("kevin hop", f"{title}: {body}"))
            else:
                self._notif_limit_active = False
        for title, body in toasts:
            self._native_toast_async(title, body)

    def get_app_settings(self) -> dict:
        data = dict(self._settings)
        data["hide_limit_banner"] = bool(self._engine.banner_on)
        data["turbo"] = bool(self._settings.get("turbo", True))
        data["plan_override"] = self._engine.plan.override
        data["usage_refresh_seconds"] = int(self._engine.plan.refresh_seconds)
        data["notify_limits"] = bool(self._settings.get("notify_limits", True))
        # Autostart lives in the Windows Run key (value "kevin-hop"), not in the
        # shared openhop settings file, so reading it cannot fight openhop's own entry.
        data["start_with_windows"] = _autostart_registered()
        data["theme"] = self._theme
        data["tray_available"] = False
        data["ui_lang"] = self._ui_lang()
        return data

    def get_plan(self, refresh: bool = False) -> dict:
        if refresh:
            threading.Thread(
                target=self._engine.plan.refresh, kwargs={"force": True}, name="plan-refresh", daemon=True
            ).start()
        state = self._engine.plan.state()
        state["ok"] = True
        state["refreshing"] = bool(self._engine.plan.refreshing())
        state["notify_limits"] = bool(self._settings.get("notify_limits", True))
        return state

    def refresh_plan(self) -> dict:
        return self.get_plan(True)

    def set_plan_override(self, value: str) -> dict:
        return self.set_app_setting("plan_override", value)

    def _themes_meta(self) -> list[dict]:
        return themes.list_meta()

    def get_theme(self) -> dict:
        with self._lock:
            tid = self._theme
            view = str(self._prefs.get("view", "simple") or "simple")
        if view not in ("simple", "advanced", "ranking", "styles"):
            view = "simple"
        return {
            "ok": True,
            "theme": tid,
            "view": view,
            "css": themes.css_for(tid),
            "themes": themes.list_meta(),
            "custom": themes.custom_records(),
            "message": "",
        }

    def set_theme(self, theme_id: str) -> dict:
        tid = str(theme_id or "").strip().lower()
        if tid not in themes.THEMES and tid not in themes.CUSTOM_THEMES:
            return {"ok": False, "message": f"Unknown theme: {theme_id}"}
        with self._lock:
            self._theme = tid
            self._settings["theme"] = tid
            self._save_settings()
            meta = themes.get(tid)
            try:
                self._engine.set_theme(meta["c1"], meta["c2"])
            except Exception:
                _log("theme sync failed:\n" + traceback.format_exc())
        return {
            "ok": True,
            "theme": tid,
            "css": themes.css_for(tid),
            "themes": themes.list_meta(),
            "custom": themes.custom_records(),
            "message": "",
        }

    # ---- styles (presets + colour-pad custom styles) --------------------
    def set_view(self, view: str) -> dict:
        v = str(view or "").strip().lower()
        if v not in ("simple", "advanced", "ranking", "styles"):
            return {"ok": False, "message": "Unknown view."}
        with self._lock:
            if self._prefs.get("view") != v:
                self._prefs["view"] = v
                self._save_persist_locked()
        return {"ok": True, "view": v, "message": ""}

    def get_styles(self) -> dict:
        with self._lock:
            active = self._theme
        return {
            "ok": True,
            "active": active,
            "presets": themes.preset_meta(),
            "custom": themes.custom_meta(),
            "records": themes.custom_records(),
            "themes": themes.list_meta(),
            "defaults": dict(themes.DEFAULT_CUSTOM),
            "max_custom": themes.MAX_CUSTOM,
            "message": "",
        }

    def preview_style(self, accent: str, accent2: str, bg: str, mode: str = "glass") -> dict:
        try:
            res = themes.preview_style(accent, accent2, bg, mode)
        except Exception as exc:
            _log("style preview failed:\n" + traceback.format_exc())
            return {"ok": False, "message": str(exc), "css": "", "meta": {}}
        return res

    def save_style(self, name: str, accent: str, accent2: str, bg: str,
                   mode: str = "glass", style_id: str = "") -> dict:
        with self._lock:
            rec, err = themes.save_custom(name, accent, accent2, bg, mode, style_id)
            if err or not rec:
                return {"ok": False, "message": err or "Could not save style."}
            self._save_persist_locked()
        applied = self.set_theme(rec["id"])
        if not applied.get("ok"):
            return applied
        return {
            "ok": True,
            "id": rec["id"],
            "theme": rec["id"],
            "css": applied["css"],
            "themes": themes.list_meta(),
            "custom": themes.custom_meta(),
            "records": themes.custom_records(),
            "presets": themes.preset_meta(),
            "message": "Style saved and applied.",
        }

    def delete_style(self, style_id: str) -> dict:
        sid = str(style_id or "").strip().lower()
        with self._lock:
            if not themes.delete_custom(sid):
                return {"ok": False, "message": "Style not found."}
            self._save_persist_locked()
            switched = self._theme == sid
            if switched:
                self._theme = themes.DEFAULT_ID
                self._settings["theme"] = self._theme
                self._save_settings()
                try:
                    meta = themes.get(self._theme)
                    self._engine.set_theme(meta["c1"], meta["c2"])
                except Exception:
                    _log("theme sync failed:\n" + traceback.format_exc())
            active = self._theme
        return {
            "ok": True,
            "deleted": sid,
            "switched": switched,
            "theme": active,
            "css": themes.css_for(active),
            "themes": themes.list_meta(),
            "custom": themes.custom_meta(),
            "records": themes.custom_records(),
            "presets": themes.preset_meta(),
            "message": "Style deleted." + (" Switched back to Liquid Glass." if switched else ""),
        }

    def set_app_setting(self, key: str, value: Any) -> dict:
        key = str(key)
        if key == "theme":
            return self.set_theme(str(value))
        if key == "start_with_windows":
            return self.toggle_autostart(_as_bool(value))
        if key == "language":
            if value not in ("auto", "en", "es"):
                return {"ok": False, "message": "Unknown language."}
            self._settings["language"] = value
            self._save_settings()
            return {"ok": True, "message": "", "ui_lang": self._ui_lang(), "value": value}
        if key == "plan_override":
            normalized = plan_mod.normalize_override(value)
            self._engine.set_plan_override(normalized)
            with self._lock:
                self._settings[key] = normalized
                self._save_settings()
            message = "Plan set to auto-detect." if normalized == "auto" else f"Plan set to {plan_mod.PLAN_LABELS.get(normalized, normalized)}."
            return {"ok": True, "message": message, "value": normalized, "plan": self._engine.plan.state()}
        if key == "usage_refresh_seconds":
            try:
                secs = int(float(value))
            except (TypeError, ValueError):
                return {"ok": False, "message": "Invalid refresh interval."}
            secs = self._engine.plan.set_refresh_seconds(secs)
            with self._lock:
                self._settings[key] = secs
                self._save_settings()
            return {"ok": True, "message": "", "value": secs}
        if key not in APP_SETTING_DEFAULTS:
            return {"ok": False, "message": f"Unknown setting: {key}"}
        default = APP_SETTING_DEFAULTS[key]
        if isinstance(default, bool):
            saved: Any = _as_bool(value)
        elif isinstance(default, str):
            saved = str(value or "").strip()[:120]
        else:
            saved = value
        if key == "hide_limit_banner":
            self._settings[key] = False
            self._save_settings()
            return {
                "ok": False,
                "message": "Automatic banner removal and OpenCode restarts on limits are off.",
                "value": False,
            }
        elif key == "new_chat_on_limit":
            self._settings[key] = False
            self._save_settings()
            return {
                "ok": False,
                "message": "Automatic new chats on limits are off.",
                "value": False,
            }
        elif key == "turbo":
            self._settings[key] = bool(saved)
            with self._lock:
                self._last_sync = time.time()
                self._save_persist_locked()
        else:
            self._settings[key] = saved
        self._save_settings()
        return {"ok": True, "message": "", "value": saved}

    def get_token_stats(self) -> dict:
        return self._token_stats()

    # ---- updates (GitHub Releases) --------------------------------------
    def _update_enabled(self) -> bool:
        return os.environ.get("KEVIN_HOP_DISABLE_UPDATE") != "1"

    def _update_loop(self) -> None:
        # Wait for the window, then check once at startup (with prompt) and
        # keep looking for new releases while the app is running.
        for _ in range(30):
            if self._stop.wait(0.2):
                return
            if self._window is not None:
                break
        if self._stop.wait(1.5):
            return
        if not self._stop.is_set():
            try:
                self._refresh_update(notify=True, prompt=True)
            except Exception:
                _log("startup update check failed:\n" + traceback.format_exc())
        while not self._stop.wait(UPDATE_CHECK_INTERVAL):
            if not self._update_enabled():
                return
            try:
                self._refresh_update(notify=True, prompt=False)
            except Exception:
                _log("update check failed:\n" + traceback.format_exc())

    def _refresh_update(self, notify: bool = False, prompt: bool = False, timeout: float = 6.0) -> dict:
        try:
            info = _fetch_latest_release(timeout=timeout)
        except Exception as exc:
            with self._update_lock:
                self._update_info["checked_at"] = time.time()
                self._update_info["error"] = str(exc)[:240] or exc.__class__.__name__
                info = dict(self._update_info)
        else:
            info["checked_at"] = time.time()
            info["error"] = ""
            with self._update_lock:
                self._update_info = dict(info)
        available = bool(info.get("available"))
        latest = str(info.get("latest") or APP_VERSION)
        should_prompt = False
        if available:
            with self._lock:
                notify_on = bool(self._settings.get("notify_updates", True))
            with self._update_lock:
                toast = bool(notify and notify_on and self._update_notified != latest)
                if toast:
                    self._update_notified = latest
                if prompt and self._update_prompted != latest and os.environ.get("KEVIN_HOP_NO_UPDATE_PROMPT") != "1":
                    self._update_prompted = latest
                    should_prompt = True
            if toast:
                self._native_toast_async("kevin hop", f"Update available: kevin hop {latest} is ready to install.")
            self._notify_ui_update()
        if should_prompt:
            if _native_update_prompt(latest, APP_VERSION):
                self.apply_update()
        return dict(info)

    def _notify_ui_update(self) -> None:
        window = self._window
        if window is None:
            return
        try:
            window.evaluate_js("if (window.loadUpdateState) { window.loadUpdateState(); }")
        except Exception:
            pass

    def _refresh_update_async(self, timeout: float = 6.0) -> None:
        if not self._update_enabled():
            return
        with self._update_lock:
            if self._update_checking:
                return
            self._update_checking = True

        def run() -> None:
            try:
                self._refresh_update(notify=True, prompt=False, timeout=timeout)
            except Exception:
                _log("update refresh failed:\n" + traceback.format_exc())
            finally:
                with self._update_lock:
                    self._update_checking = False

        threading.Thread(target=run, name="kevin-hop-update-check", daemon=True).start()

    def get_update_state(self) -> dict:
        with self._lock:
            post = self._prefs.get("update_post")
        if not isinstance(post, dict) or not post.get("total"):
            post = None
        now = time.time()
        with self._update_lock:
            info = dict(self._update_info)
            downloading = self._update_downloading
        if self._update_enabled() and (
            not info.get("checked_at") or now - float(info.get("checked_at") or 0) > UPDATE_CHECK_INTERVAL
        ):
            self._refresh_update_async()
        available = bool(info.get("available"))
        can_install = bool(available and info.get("asset_url"))
        latest = str(info.get("latest") or APP_VERSION)
        with self._lock:
            self._notif_update_ready = bool(available)
        return {
            "ready": bool(available),
            "can_install": can_install,
            "available": available,
            "installing": downloading,
            "latest": latest,
            "current": APP_VERSION,
            "error": str(info.get("error") or ""),
            "post": post,
            "release_url": str(info.get("release_url") or ""),
            "asset_name": str(info.get("asset_name") or ""),
            "asset_size": int(info.get("asset_size") or 0),
            "notes": str(info.get("notes") or ""),
            "checked_at": float(info.get("checked_at") or 0),
        }

    def get_notices(self) -> dict:
        with self._lock:
            override = float(self._prefs.get("maintenance_override", 0) or 0)
        overridden = override > 0 and time.time() - override < 12 * 3600
        return {
            "maintenance": {
                "mode": "off", "title": "", "message": "", "link": "", "until": 0,
                "overridden": bool(overridden),
            },
            "notices": [],
            "lang": self._ui_lang(),
        }

    # ---- main actions ---------------------------------------------------
    def set_openhop_on(self, on: bool) -> dict:
        on = bool(on)
        if on == self._engine.running:
            return {"ok": True, "message": "openhop is already " + ("on" if on else "off")}
        try:
            self._engine.toggle()
            return {"ok": True, "message": "openhop is " + ("on" if self._engine.running else "off")}
        except Exception as exc:
            return {"ok": False, "message": str(exc)}

    def hop_now(self) -> dict:
        now = time.time()
        if self._engine.hop_in_progress() or now < self._hop_busy_until:
            return {"ok": False, "message": "A hop is already running. Give it a moment."}
        self._hop_busy_until = now + 5.0
        try:
            self._engine.hop_now()
            return {"ok": True, "message": "Getting a new IP…"}
        except Exception as exc:
            self._hop_busy_until = 0.0
            return {"ok": False, "message": str(exc)}

    def launch_desktop(self) -> dict:
        path = engine_mod.resolve_desktop_exe(self._engine.cfg)
        if not path:
            return {"ok": False, "message": "OpenCode Desktop isn't installed on this PC."}
        env = engine_mod.opencode_env(self._engine.cfg, self._engine.warp)
        try:
            subprocess.Popen([path], env=env)
            self._engine.note(f"{Path(path).name} gestartet")
            return {"ok": True, "message": "Opening OpenCode Desktop…"}
        except OSError as exc:
            return {"ok": False, "message": f"Could not start {Path(path).name}: {exc}"}

    def launch_cli(self) -> dict:
        ok, message = self._engine.launch_opencode()
        if ok:
            return {"ok": True, "message": "Opening OpenCode CLI…"}
        return {"ok": False, "message": message}

    def fix_issue(self, fix: str) -> dict:
        fix = str(fix or "")
        if fix in ("hop", "new_ip", "rescue_stuck"):
            return self.hop_now()
        if fix in ("start_guard", "start_keeper"):
            self._guard_on = False
            self._keeper_on = True
            if not self._engine.running:
                self._engine.toggle()
            return {"ok": True, "message": "Background protection is on; automatic IP rotation on limits stays off."}
        if fix in ("warp_connect", "repair_warp"):
            return self.repair_warp_connection()
        if fix == "use_tor":
            return {"ok": False, "message": "Tor isn't wired into kevin hop; WARP is the supported route."}
        self._engine.fix_everything()
        return {"ok": True, "message": "Checking everything…"}

    def repair_warp_connection(self) -> dict:
        def work() -> None:
            try:
                self._engine.warp.set_proxy_mode()
                self._engine.warp.connect()
            except Exception:
                _log("WARP repair failed:\n" + traceback.format_exc())
            finally:
                self._force_egress.set()

        threading.Thread(target=work, name="openhop-warp-repair", daemon=True).start()
        return {"ok": True, "message": "Repairing WARP…"}

    def warp_connect(self) -> dict:
        def work() -> None:
            try:
                self._engine.warp.set_proxy_mode()
                self._engine.warp.connect()
            except Exception:
                _log("WARP connect failed:\n" + traceback.format_exc())
            finally:
                self._force_egress.set()

        threading.Thread(target=work, name="openhop-warp-connect", daemon=True).start()
        return {"ok": True, "message": "Connecting WARP…"}

    def warp_disconnect(self) -> dict:
        def work() -> None:
            try:
                self._engine.warp.disconnect()
            except Exception:
                _log("WARP disconnect failed:\n" + traceback.format_exc())
            finally:
                self._force_egress.set()

        threading.Thread(target=work, name="openhop-warp-disconnect", daemon=True).start()
        return {"ok": True, "message": "Disconnecting WARP…"}

    def set_egress_mode(self, mode: str, addr: str = "", ptype: str = "socks5") -> dict:
        if str(mode) != "warp":
            return {"ok": False, "message": "kevin hop only supports Cloudflare WARP."}
        self._egress_mode = "warp"
        self._save_prefs()
        return {"ok": True, "message": "Using Cloudflare WARP."}

    def set_warp_scope(self, scope: str) -> dict:
        if str(scope) != "isolated":
            return {"ok": False, "message": "kevin hop uses WARP proxy mode (OpenCode only)."}
        self._warp_scope = "isolated"
        self._save_prefs()
        return {"ok": True, "message": "WARP proxy mode stays isolated to OpenCode."}

    def set_edge_override(self, edge: str) -> dict:
        choice = str(edge or "auto").strip()
        if choice != "auto" and choice not in self._edge_pool:
            return {"ok": False, "message": "Unknown edge endpoint."}
        self._edge_override = choice
        with self._lock:
            self._prefs["edge_pool"] = list(self._edge_pool)
            self._save_persist_locked()
        return {"ok": True, "message": "Edge set to automatic." if choice == "auto" else f"Edge pinned to {choice}."}

    def reroll_edge(self) -> dict:
        if len(self._edge_pool) > 1:
            self._edge_pool = self._edge_pool[1:] + self._edge_pool[:1]
        self._edge_override = "auto"
        with self._lock:
            self._prefs["edge_pool"] = list(self._edge_pool)
            self._save_persist_locked()
        pinned = self._edge_pool[0] if self._edge_pool else ""
        return {"ok": True, "message": f"New edge selected: {pinned}" if pinned else "New edge selected."}

    def clear_blacklist(self) -> dict:
        with self._lock:
            self._blacklist = []
            self._used_ips = {"tried_today": 0, "used_up": 0}
            self._burned_total = 0
            self._reported_today = 0
            self._reported_total = 0
            self._burned_ip = ""
            self._last_burned_ip = ""
            self._last_sync = time.time()
            self._save_persist_locked()
        return {"ok": True, "message": "Blacklist cleared."}

    def toggle_worker(self, kind: str, on: bool) -> dict:
        kind = str(kind or "")
        if kind == "guard":
            self._guard_on = False
            return {
                "ok": False,
                "message": "Automatic IP rotation on limits is off. Use Get a new IP for a manual hop.",
                "kind": kind,
                "on": False,
            }
        if kind == "keeper":
            self._keeper_on = bool(on)
        else:
            return {"ok": False, "message": "Unknown worker."}
        self._save_prefs()
        return {"ok": True, "message": "", "kind": kind, "on": bool(on)}

    def toggle_desktop_service_proxy(self, on: bool) -> dict:
        self._desktop_service_wired = bool(on)
        self._save_prefs()
        return {"ok": True, "message": "", "on": bool(on)}

    def toggle_auto_resume(self, on: bool) -> dict:
        self._auto_resume = bool(on)
        try:
            self._engine.cfg.setdefault("compress", {})["auto_continue"] = bool(on)
            config.save(self._engine.cfg)
        except Exception:
            _log("auto_continue save failed:\n" + traceback.format_exc())
        self._save_prefs()
        return {"ok": True, "message": "", "on": bool(on)}

    def toggle_strict_mode(self, on: bool) -> dict:
        self._strict = bool(on)
        self._save_prefs()
        return {"ok": True, "message": "", "on": bool(on)}

    def toggle_firewall(self, on: bool) -> dict:
        self._firewall = bool(on)
        self._save_prefs()
        return {"ok": True, "message": "", "on": bool(on)}

    def toggle_autostart(self, on: bool) -> dict:
        on = bool(on)
        ok, message = _set_autostart(on)
        if not ok:
            return {"ok": False, "message": message}
        return {"ok": True, "message": "Autostart on." if on else "Autostart off.", "start_with_windows": on}

    def install_or_repair(self) -> dict:
        self._engine.fix_everything()
        return {"ok": True, "message": "Checking everything…"}

    def fix_opencode_service(self) -> dict:
        self._engine.fix_everything()
        return {"ok": True, "message": "Checking OpenCode…"}

    def _endpoint_probes(self, force: bool = False) -> list[dict]:
        now = time.time()
        with self._lock:
            cached = self._endpoint_cache
            if not force and cached and now - cached[0] < 15.0:
                return [dict(x) for x in cached[1]]
        results = _probe_endpoints(CLEAN_ENDPOINTS, timeout=1.2)
        with self._lock:
            self._endpoint_cache = (now, results)
        return [dict(x) for x in results]

    def auto_heal_endpoint(self) -> dict:
        results = self._endpoint_probes(force=True)
        alive = [r for r in results if r.get("latency")]
        if not alive:
            return {"ok": False, "message": "No clean endpoint responded."}
        best = min(alive, key=lambda r: int(r["latency"]))
        best_ep, best_ms = str(best["endpoint"]), int(best["latency"])
        self._clean_endpoint = best_ep
        with self._lock:
            self._prefs["clean_endpoint"] = best_ep
            self._save_persist_locked()
        return {"ok": True, "message": f"Using {best_ep} ({best_ms} ms).", "best": best_ep, "latency": best_ms}

    def reset_clean_endpoint(self) -> dict:
        self._clean_endpoint = ""
        with self._lock:
            self._prefs.pop("clean_endpoint", None)
            self._save_persist_locked()
        return {"ok": True, "message": "Clean endpoint reset to automatic."}

    def set_clean_endpoint(self, endpoint: str) -> dict:
        ep = str(endpoint or "").strip()
        if ep not in CLEAN_ENDPOINTS and not _valid_hostport(ep):
            return {"ok": False, "message": "Unknown clean endpoint."}
        self._clean_endpoint = ep
        with self._lock:
            self._prefs["clean_endpoint"] = ep
            self._save_persist_locked()
        return {"ok": True, "message": f"Clean endpoint saved: {ep}", "endpoint": ep}

    def test_clean_endpoints(self) -> dict:
        results = self._endpoint_probes(force=True)
        alive = [r for r in results if r.get("latency")]
        best = min(alive, key=lambda r: int(r["latency"])) if alive else None
        endpoints = []
        for r in results:
            item = dict(r)
            item["selected"] = str(r["endpoint"]) == self._clean_endpoint
            item["best"] = bool(best and r["endpoint"] == best["endpoint"])
            endpoints.append(item)
        return {
            "ok": True,
            "endpoints": endpoints,
            "best": best["endpoint"] if best else "",
            "best_latency": int(best["latency"]) if best else 0,
            "selected": self._clean_endpoint,
            "message": "",
        }

    def rotate_custom_proxy(self) -> dict:
        return {"ok": False, "message": "Custom proxy routing isn't wired into kevin hop; Cloudflare WARP is the supported route."}

    def rotate_tor_circuit(self) -> dict:
        return {"ok": False, "message": "Tor isn't wired into kevin hop; Cloudflare WARP is the supported route."}

    def toggle_tor_service(self, on: bool) -> dict:
        return {"ok": False, "message": "Tor isn't wired into kevin hop; Cloudflare WARP is the supported route."}

    def import_proxy_list(self, ptype: str = "socks5") -> dict:
        ptype = str(ptype or "socks5").lower()
        if ptype not in ("socks5", "socks4", "http", "https"):
            return {"ok": False, "text": "", "message": "Unknown proxy type."}
        text = ""
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", "Get-Clipboard -Raw"],
                capture_output=True, text=True, timeout=5.0, creationflags=CREATE_NO_WINDOW,
            )
            if proc.returncode == 0:
                text = proc.stdout or ""
        except Exception:
            text = ""
        lines: list[str] = []
        seen: set[str] = set()
        for raw in text.splitlines():
            ln = raw.strip()
            if _valid_proxy_line(ln) and ln not in seen:
                seen.add(ln)
                lines.append(ln)
        if not lines:
            return {"ok": False, "text": "", "message": "Clipboard has no proxy entries (host:port per line)."}
        return {
            "ok": True,
            "text": "\n".join(lines),
            "count": len(lines),
            "message": f"Imported {len(lines)} proxy line(s) from the clipboard.",
        }

    # ---- VPN / WireGuard (detection + file management; routing stays WARP) ----
    def _known_vpns(self) -> list[dict]:
        return [{"id": k["id"], "name": k["name"], "plan": k["plan"]} for k in KNOWN_VPNS]

    def _scan_installed_vpns(self) -> list[dict]:
        now = time.time()
        with self._lock:
            if self._vpn_scan_cache and now - self._vpn_scan_cache[0] < 20.0:
                return self._vpn_scan_cache[1]["vpns"]
        found: dict[str, str] = {}
        if winreg is not None:
            roots = [
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            ]
            for root, sub in roots:
                try:
                    with winreg.OpenKey(root, sub) as key:
                        count = winreg.QueryInfoKey(key)[0]
                        for i in range(min(count, 400)):
                            try:
                                name = winreg.EnumKey(key, i)
                                with winreg.OpenKey(key, name) as item:
                                    try:
                                        display = str(winreg.QueryValueEx(item, "DisplayName")[0] or "")
                                    except OSError:
                                        continue
                                    low = display.lower()
                                    for k in KNOWN_VPNS:
                                        if any(m in low for m in k["match"]) and k["id"] not in found:
                                            found[k["id"]] = self._find_vpn_exe(k["id"]) or ""
                            except OSError:
                                continue
                except OSError:
                    continue
        for k in KNOWN_VPNS:
            if k["id"] in found:
                continue
            exe = self._find_vpn_exe(k["id"])
            if exe:
                found[k["id"]] = exe
        vpns = []
        for k in KNOWN_VPNS:
            if k["id"] in found:
                vpns.append({
                    "id": k["id"], "name": k["name"], "plan": k["plan"], "icon": "",
                    "connected": False, "ip": "", "manual": False, "exe": found[k["id"]],
                })
        with self._lock:
            self._vpn_scan_cache = (now, {"vpns": vpns})
        return vpns

    def _find_vpn_exe(self, vid: str) -> str:
        roots = [
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
            os.environ.get("LOCALAPPDATA", ""),
        ]
        table = {
            "protonvpn": [r"Proton\VPN\ProtonVPN.exe", r"Proton VPN\ProtonVPN.exe"],
            "nordvpn": [r"NordVPN\NordVPN.exe"],
            "expressvpn": [r"ExpressVPN\ExpressVPN.exe"],
            "surfshark": [r"Surfshark\Surfshark.exe"],
            "windscribe": [r"Windscribe\Windscribe.exe"],
            "mullvad": [r"Mullvad VPN\mullvad-vpn.exe"],
            "cyberghost": [r"CyberGhost 8\CyberGhost.exe"],
            "pia": [r"Private Internet Access\pia-client.exe"],
            "tunnelbear": [r"TunnelBear\TunnelBear.exe"],
        }
        for root in roots:
            if not root:
                continue
            for rel in table.get(vid, []):
                cand = Path(root) / rel
                if cand.is_file():
                    return str(cand)
        return ""

    def _wg_confs(self) -> list[dict]:
        folder = _wg_dir()
        items: list[dict] = []
        if folder.is_dir():
            for path in sorted(folder.glob("*.conf")):
                try:
                    text = path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                meta = _parse_wg_conf(text, path.name)
                items.append({"name": path.stem, "label": meta["label"], "endpoint": meta["endpoint"], "exit_ip": meta["exit_ip"]})
        return items

    def detect_vpns(self) -> dict:
        vpns = self._scan_installed_vpns()
        with self._lock:
            manual = list(self._prefs.get("manual_vpns", []) or [])
            current_wg = str(self._prefs.get("wg_current", "") or "")
        for m in manual:
            if not isinstance(m, dict) or not m.get("id"):
                continue
            vpns.append({
                "id": str(m["id"]), "name": str(m.get("name") or "VPN"), "plan": "",
                "icon": "", "connected": False, "ip": "", "manual": True,
                "exe": str(m.get("exe") or ""),
            })
        confs = self._wg_confs()
        names = [c["name"] for c in confs]
        if current_wg not in names:
            current_wg = names[0] if names else ""
        vpns.append({
            "id": "wireguard", "kind": "wireguard", "name": "WireGuard",
            "confs": confs, "current": current_wg, "connected": False,
        })
        return {"ok": True, "vpns": vpns, "known": self._known_vpns(), "adapters": self._vpn_adapters(), "message": ""}

    def _vpn_adapters(self) -> list[dict]:
        adapters: list[dict] = []
        try:
            ps = "Get-NetAdapter | Select-Object Name,InterfaceDescription,Status | ConvertTo-Json -Compress"
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                capture_output=True, text=True, timeout=5.0, creationflags=CREATE_NO_WINDOW,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                raw = json.loads(proc.stdout)
                if isinstance(raw, dict):
                    raw = [raw]
                for item in raw or []:
                    if not isinstance(item, dict):
                        continue
                    name = str(item.get("Name") or "")
                    desc = str(item.get("InterfaceDescription") or "")
                    if name:
                        adapters.append({"name": name, "desc": desc, "connected": str(item.get("Status") or "").lower() == "up"})
        except Exception:
            adapters = []
        return adapters

    def set_vpn(self, vpn_id: str) -> dict:
        return {"ok": False, "message": "VPN routing isn't wired into kevin hop; Cloudflare WARP is the supported route."}

    def add_manual_vpn(self, name: str, exe: str, adapter: str = "") -> dict:
        name = _clean_text(name, 40)
        exe = str(exe or "").strip().strip('"')
        adapter = _clean_text(adapter, 80)
        if not name:
            return {"ok": False, "message": "Enter a name for the VPN."}
        if not exe or not Path(exe).is_file() or Path(exe).suffix.lower() != ".exe":
            return {"ok": False, "message": "Pick the VPN's .exe file first."}
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "vpn"
        vid = "manual-" + slug[:24] + "-" + hashlib.sha1(exe.lower().encode("utf-8")).hexdigest()[:4]
        with self._lock:
            manual = [m for m in (self._prefs.get("manual_vpns", []) or []) if isinstance(m, dict) and m.get("id") != vid]
            manual.append({"id": vid, "name": name, "exe": exe, "adapter": adapter})
            self._prefs["manual_vpns"] = manual[-20:]
            self._save_persist_locked()
            self._vpn_scan_cache = None
        return {"ok": True, "id": vid, "message": "VPN added."}

    def remove_manual_vpn(self, vpn_id: str) -> dict:
        vid = str(vpn_id or "")
        with self._lock:
            before = [m for m in (self._prefs.get("manual_vpns", []) or []) if isinstance(m, dict)]
            manual = [m for m in before if m.get("id") != vid]
            if len(manual) == len(before):
                return {"ok": False, "message": "VPN not found."}
            self._prefs["manual_vpns"] = manual
            self._save_persist_locked()
            self._vpn_scan_cache = None
        return {"ok": True, "message": "VPN removed."}

    def pick_vpn_exe(self) -> dict:
        path = self._pick_file_dialog(file_types=("Programs (*.exe)",))
        if not path:
            return {"ok": False, "path": "", "message": ""}
        return {"ok": True, "path": path, "icon": "", "message": ""}

    def open_vpn_app(self, vpn_id: str) -> dict:
        vid = str(vpn_id or "")
        exe = ""
        with self._lock:
            for m in self._prefs.get("manual_vpns", []) or []:
                if isinstance(m, dict) and m.get("id") == vid:
                    exe = str(m.get("exe") or "")
                    break
        if not exe:
            exe = self._find_vpn_exe(vid)
        if not exe or not Path(exe).is_file():
            return {"ok": False, "message": "Couldn't find that VPN's app."}
        try:
            subprocess.Popen([exe])
            return {"ok": True, "message": "Opening VPN…"}
        except OSError as exc:
            return {"ok": False, "message": str(exc)}

    def _pick_file_dialog(self, file_types: tuple[str, ...] = (), multiple: bool = False) -> list[str] | str:
        window = self._window
        if window is None:
            return [] if multiple else ""
        try:
            dialog = getattr(webview, "FileDialog", None)
            kind = getattr(dialog, "OPEN", None) if dialog is not None else None
            if kind is None:
                kind = getattr(webview, "OPEN_DIALOG", 10)
            res = window.create_file_dialog(kind, allow_multiple=multiple, file_types=file_types)
        except Exception:
            res = None
        if not res:
            return [] if multiple else ""
        if multiple:
            return [str(x) for x in res]
        return str(res[0]) if isinstance(res, (list, tuple)) else str(res)

    def voice_status(self) -> dict:
        return {"ok": False, "size_mb": 0, "installed": False, "downloading": False,
                "done": 0, "total": 0, "error": ""}

    def voice_install(self) -> dict:
        return {"ok": False, "message": "Voice typing isn't available in kevin hop."}

    def voice_remove(self) -> dict:
        return {"ok": True, "message": ""}

    def wg_import(self) -> dict:
        picked = self._pick_file_dialog(file_types=("WireGuard config (*.conf)",), multiple=True)
        files = [p for p in picked if Path(p).is_file() and Path(p).suffix.lower() == ".conf"] if isinstance(picked, list) else []
        if not files:
            return {"ok": False, "message": "No WireGuard .conf files selected."}
        folder = _wg_dir()
        added = 0
        try:
            folder.mkdir(parents=True, exist_ok=True)
            for src in files:
                data = Path(src).read_bytes()
                if len(data) > 128 * 1024:
                    continue
                name = re.sub(r"[^A-Za-z0-9_.-]+", "-", Path(src).stem).strip("-") or "wg"
                (folder / f"{name}.conf").write_bytes(data)
                added += 1
        except OSError as exc:
            return {"ok": False, "message": str(exc)}
        if not added:
            return {"ok": False, "message": "No valid WireGuard files were added."}
        with self._lock:
            confs = self._wg_confs()
            names = [c["name"] for c in confs]
            if str(self._prefs.get("wg_current", "") or "") not in names:
                self._prefs["wg_current"] = names[0] if names else ""
            self._save_persist_locked()
        return {"ok": True, "message": f"Added {added} WireGuard file(s)."}

    def wg_use(self, name: str) -> dict:
        want = str(name or "")
        names = [c["name"] for c in self._wg_confs()]
        if want not in names:
            return {"ok": False, "message": "That WireGuard file isn't there anymore."}
        with self._lock:
            self._prefs["wg_current"] = want
            self._save_persist_locked()
        return {"ok": True, "message": "WireGuard server selected."}

    def wg_remove(self, name: str) -> dict:
        want = str(name or "")
        if not re.match(r"^[A-Za-z0-9_.-]{1,80}$", want):
            return {"ok": False, "message": "Unknown WireGuard file."}
        path = _wg_dir() / f"{want}.conf"
        try:
            if path.is_file():
                path.unlink()
        except OSError as exc:
            return {"ok": False, "message": str(exc)}
        with self._lock:
            if str(self._prefs.get("wg_current", "") or "") == want:
                confs = self._wg_confs()
                self._prefs["wg_current"] = confs[0]["name"] if confs else ""
            self._save_persist_locked()
        return {"ok": True, "message": "WireGuard file removed."}

    def deep_reset_identity(self) -> dict:
        with self._lock:
            self._prefs.pop("ranking", None)
            self._prefs.pop("last_report_sent", None)
            self._last_report_sent = 0.0
            self._rank_link_code = None
            self._blacklist = []
            self._used_ips = {"tried_today": 0, "used_up": 0}
            self._burned_total = 0
            self._reported_today = 0
            self._reported_total = 0
            self._burned_ip = ""
            self._last_burned_ip = ""
            self._last_sync = time.time()
            self._save_persist_locked()
        return {"ok": True, "message": "Local identity reset: ranking profile and counters cleared. WARP keys were not changed."}

    def uninstall_all(self) -> dict:
        return {"ok": False, "message": "Uninstall isn't available from inside kevin hop. Remove kevin-hop.exe manually; openhop and OpenCode stay untouched."}

    def maintenance_continue(self) -> dict:
        with self._lock:
            self._prefs["maintenance_override"] = time.time()
            self._save_persist_locked()
        return {"ok": True, "message": ""}

    def test_notification(self, kind: str = "info") -> dict:
        kind = str(kind or "info").strip().lower()
        samples = {
            "info": ("Test notification", "Everything is working as expected."),
            "problem": ("Problem alert", "This is what a problem alert looks like."),
            "hop": ("New IP", "A new IP was requested for your session."),
            "update": ("Update ready", "A new version of kevin hop is ready to install."),
        }
        if kind not in samples:
            kind = "info"
        title, body = samples[kind]
        self._native_toast_async("kevin hop", f"{title}: {body}")
        return {
            "ok": True,
            "message": "",
            "native": True,
            "notification": {
                "kind": kind,
                "title": title,
                "body": body,
                "at": int(time.time()),
            },
        }

    def dismiss_notice(self, notice_id: str) -> dict:
        nid = str(notice_id or "")[:120]
        if nid:
            with self._lock:
                dismissed = self._prefs.get("notices_dismissed") if isinstance(self._prefs.get("notices_dismissed"), dict) else {}
                dismissed[nid] = time.time()
                if len(dismissed) > 100:
                    for key in sorted(dismissed, key=dismissed.get)[: len(dismissed) - 100]:
                        dismissed.pop(key, None)
                self._prefs["notices_dismissed"] = dismissed
                self._save_persist_locked()
        return {"ok": True, "message": ""}

    def ad_seen(self, notice_id: str, where: str = "", order: str = "") -> dict:
        nid = str(notice_id or "")[:120]
        if nid:
            with self._lock:
                seen = self._prefs.get("ads_seen") if isinstance(self._prefs.get("ads_seen"), list) else []
                seen.append({"id": nid, "where": str(where or "")[:16], "order": str(order or "")[:32], "at": int(time.time())})
                self._prefs["ads_seen"] = seen[-100:]
                self._save_persist_locked()
        return {"ok": True, "message": ""}

    def open_ads_panel(self) -> dict:
        return self.open_link("https://advertise.openhop.cfd/")

    def check_update(self) -> dict:
        info = self._refresh_update(notify=False, prompt=False, timeout=8.0)
        state = self.get_update_state()
        if info.get("available"):
            state["ok"] = True
            state["message"] = f"kevin hop {state['latest']} is available."
        elif info.get("error"):
            state["ok"] = False
            state["message"] = "Couldn't check for updates."
        else:
            state["ok"] = True
            state["message"] = f"kevin hop {APP_VERSION} is up to date."
        return state

    def run_update_checks(self) -> dict:
        state = self.get_update_state()
        state["ok"] = True
        state["message"] = "All checks passed."
        return state

    def apply_update(self) -> dict:
        with self._update_lock:
            info = dict(self._update_info)
            if self._update_downloading:
                return {"ok": True, "message": f"Downloading kevin hop {info.get('latest') or ''}…"}
            available = bool(info.get("available"))
            asset_url = str(info.get("asset_url") or "")
            latest = str(info.get("latest") or APP_VERSION)
            expected_size = int(info.get("asset_size") or 0)
            if not available or not asset_url:
                return {"ok": False, "message": f"No update available. You're running kevin hop {APP_VERSION}."}
            self._update_downloading = True
        threading.Thread(
            target=self._download_and_run_update,
            args=(asset_url, latest, expected_size),
            name="kevin-hop-update-download",
            daemon=True,
        ).start()
        return {"ok": True, "message": f"Downloading kevin hop {latest}…"}

    def _download_and_run_update(self, asset_url: str, latest: str, expected_size: int = 0) -> None:
        target_dir = Path(tempfile.gettempdir()) / "kevinhop_updates"
        safe_version = re.sub(r"[^0-9A-Za-z._-]+", "_", latest) or "update"
        installer = target_dir / f"kevin-hop-setup-{safe_version}.exe"
        try:
            clean = _safe_url(asset_url, allow_http=True)
            if not clean:
                raise ValueError("Invalid update URL")
            target_dir.mkdir(parents=True, exist_ok=True)
            tmp = installer.with_suffix(".part")
            req = urllib_request.Request(clean, headers={"User-Agent": f"kevin-hop/{APP_VERSION}"})
            with urllib_request.urlopen(req, timeout=60) as resp, open(tmp, "wb") as fh:
                total = 0
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > 300 * 1024 * 1024:
                        raise ValueError("Update file is too large")
                    fh.write(chunk)
            if tmp.stat().st_size < 500_000:
                raise ValueError("Update download was incomplete")
            if expected_size > 0 and tmp.stat().st_size != expected_size:
                raise ValueError("Update download size mismatch")
            with open(tmp, "rb") as fh:
                if fh.read(2) != b"MZ":
                    raise ValueError("Update file is not a Windows installer")
            os.replace(tmp, installer)
            flags = CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
            subprocess.Popen(
                [str(installer), "--update", "--launch"],
                cwd=str(target_dir),
                creationflags=flags,
                close_fds=True,
            )
            with self._update_lock:
                self._update_downloading = False
            threading.Timer(1.2, self._quit_for_update).start()
        except Exception as exc:
            with self._update_lock:
                self._update_downloading = False
                self._update_info["error"] = str(exc)[:240] or exc.__class__.__name__
            _log("update download failed:\n" + traceback.format_exc())
            self._native_toast_async("kevin hop", f"Update failed: {exc}")

    def _quit_for_update(self) -> None:
        try:
            self.quit_app()
        except Exception:
            pass

    # ---- clipboard / links / folders -----------------------------------
    def copy_text(self, text: str) -> dict:
        payload = str(text if text is not None else "")
        if _clipboard_set(payload):
            return {"ok": True, "message": "Copied."}
        try:
            proc = subprocess.run(
                ["clip.exe"], input=payload.encode("utf-16-le"), capture_output=True,
                creationflags=CREATE_NO_WINDOW, timeout=3.0,
            )
            if proc.returncode == 0:
                return {"ok": True, "message": "Copied."}
        except Exception:
            pass
        return {"ok": False, "message": "Couldn't access the clipboard."}

    def open_link(self, url: str) -> dict:
        clean = _safe_url(url, allow_http=False)
        if not clean:
            return {"ok": False, "message": "Only https links are allowed."}
        try:
            webbrowser.open(clean)
            return {"ok": True, "url": clean}
        except Exception as exc:
            return {"ok": False, "message": str(exc)}

    def open_external_url(self, url: str) -> dict:
        clean = _safe_url(url, allow_http=True)
        if not clean:
            return {"ok": False, "message": "Only http(s) links are allowed."}
        try:
            webbrowser.open(clean)
            return {"ok": True, "url": clean}
        except Exception as exc:
            return {"ok": False, "message": str(exc)}

    def open_logs_dir(self) -> dict:
        return self._open_folder(config.config_dir())

    def open_logs_folder(self) -> dict:
        return self._open_folder(config.config_dir())

    def _open_folder(self, path: Path) -> dict:
        try:
            path.mkdir(parents=True, exist_ok=True)
            os.startfile(str(path))  # type: ignore[attr-defined]
            return {"ok": True, "message": ""}
        except Exception as exc:
            return {"ok": False, "message": str(exc)}

    def quit_app(self) -> dict:
        self._quitting = True
        self._stop.set()
        self._force_egress.set()
        try:
            self._save_settings()
            self._save_persist()
        except Exception:
            pass
        try:
            self._engine.shutdown()
        except Exception:
            pass
        window = self._window
        if window is not None:
            try:
                window.destroy()
            except Exception:
                pass
        return {"ok": True}

    # ---- report ---------------------------------------------------------
    def _report_files_payload(self, skipped: str = "") -> dict:
        files = [{"name": f["name"], "size": f["size"]} for f in self._report_files]
        payload = {"ok": True, "files": files, "total": sum(f["size"] for f in files)}
        if skipped:
            payload["skipped"] = skipped
        return payload

    def report_preview(self, refresh: bool = False) -> dict:
        now = time.time()
        if not refresh and self._last_report and now - self._last_report[1] < 5:
            text = self._last_report[0]
        else:
            try:
                text = self._build_report()
            except Exception as exc:
                return {"ok": False, "code": "collect", "message": str(exc), "text": "", "size": 0, "summary": {}}
            self._last_report = (text, now)
        plan_state = self._engine.plan.state()
        summary = {
            "version": APP_VERSION,
            "warp": self._warp_state,
            "egress": self._egress_ip,
            "hops": int(self._total_hops),
            "attachments": len(self._report_files),
            "theme": self._theme,
            "plan": plan_state.get("plan", "unknown"),
            "limit_active": bool(plan_state.get("limit_active")),
        }
        files = [{"name": f["name"], "size": f["size"]} for f in self._report_files]
        return {
            "ok": True,
            "text": text,
            "size": len(text.encode("utf-8")),
            "summary": summary,
            "files": files,
            "total": sum(f["size"] for f in files),
        }

    def _build_report(self) -> str:
        snap = self._engine.snapshot()
        lines = list(snap.get("lines") or [])[-80:]
        tokens = self._token_stats()
        db = self._db_counts()
        settings = {k: v for k, v in self._settings.items() if k not in ("contact", "email")}
        rank = self._rank_state()
        services = {
            "keeper": bool(self._keeper_on),
            "guard": bool(self._guard_on),
            "strict": bool(self._strict),
            "firewall": bool(self._firewall),
            "auto_resume": bool(self._auto_resume),
        }
        plan_state = snap.get("plan") if isinstance(snap.get("plan"), dict) else self._engine.plan.state()
        limit = plan_state.get("limit") if isinstance(plan_state.get("limit"), dict) else {}
        usage = plan_state.get("usage") if isinstance(plan_state.get("usage"), dict) else {}
        usage_bits = []
        for name in ("rolling", "weekly", "monthly"):
            win = usage.get(name)
            if isinstance(win, dict):
                usage_bits.append(f"{name} {win.get('percent', 0)}% ({win.get('status', 'ok')})")
        return "\n".join(
            [
                "kevin hop diagnostic report",
                f"Created: {time.strftime('%Y-%m-%d %H:%M:%S %z')}",
                f"App: kevin hop {APP_VERSION}",
                f"OS: {os.name} · {sys.platform} · Python {sys.version.split()[0]}",
                f"WARP: {self._warp_state} · egress: {self._egress_ip or 'unknown'} · mode: {self._egress_mode} · port open: {self._port_open}",
                f"Engine: {snap.get('status')} · hops {self._total_hops} · running {snap.get('running')}",
                f"Plan: {plan_state.get('plan', 'unknown')} · label: {plan_state.get('label', 'Unknown')} · source: {plan_state.get('source', '')} · override: {plan_state.get('override', 'auto')} · key: {plan_state.get('key_status', 'unknown')}",
                f"Plan usage: {' · '.join(usage_bits) or 'no official usage data'} · error: {plan_state.get('usage_error') or 'none'}",
                f"Plan limit: active={bool(limit.get('active'))} · kind={limit.get('kind') or 'none'} · resets_at={int(limit.get('resets_at') or 0)}",
                "Plan policy: automatic WARP hop on limits is off (manual hop only)",
                f"Services: {json.dumps(services, sort_keys=True)} · theme: {self._theme} · clean endpoint: {self._clean_endpoint or 'auto'}",
                f"Ranking: joined={bool(rank.get('joined'))} · handle={rank.get('handle', '') if rank.get('joined') else ''}",
                f"Tokens: input {tokens.get('input', 0)} · output {tokens.get('output', 0)} · cache {tokens.get('cache_read', 0)} · sessions {tokens.get('sessions', 0)}",
                f"OpenCode DB: projects {db.get('projects', 0)} · sessions {db.get('sessions', 0)}",
                f"OpenCode log: {snap.get('log') or 'not found'}",
                f"Settings: {json.dumps(settings, ensure_ascii=False, sort_keys=True)}",
                f"Attachments: {', '.join(f['name'] for f in self._report_files) or 'none'}",
                "",
                "===== watcher log =====",
                *lines,
            ]
        )

    def report_pick_files(self) -> dict:
        if self._window is None:
            return {"ok": False, "code": "dialog", "files": [{"name": f["name"], "size": f["size"]} for f in self._report_files],
                    "total": sum(f["size"] for f in self._report_files), "message": "File picker isn't available."}
        picked = self._pick_file_dialog(
            file_types=("Pictures (*.png;*.jpg;*.jpeg;*.gif;*.webp)", "Logs (*.log;*.txt)"),
            multiple=True,
        )
        skipped = ""
        paths = [p for p in picked if isinstance(p, str) and p] if isinstance(picked, list) else []
        existing = {f["path"] for f in self._report_files}
        for raw in paths:
            path = Path(raw)
            if len(self._report_files) >= REPORT_MAX_FILES:
                skipped = "count"
                break
            ext = path.suffix.lower()
            if ext not in REPORT_EXTS or not path.is_file():
                skipped = "type"
                continue
            try:
                size = path.stat().st_size
            except OSError:
                skipped = "type"
                continue
            if size <= 0 or sum(f["size"] for f in self._report_files) + size > REPORT_MAX_BYTES:
                skipped = "size"
                continue
            key = str(path.resolve())
            if key in existing:
                continue
            existing.add(key)
            self._report_files.append({"name": path.name, "size": int(size), "path": key})
        return self._report_files_payload(skipped)

    def report_clear_files(self) -> dict:
        self._report_files = []
        return self._report_files_payload()

    def report_remove_file(self, index: int) -> dict:
        try:
            idx = int(index)
        except (TypeError, ValueError):
            idx = -1
        if 0 <= idx < len(self._report_files):
            self._report_files.pop(idx)
        return self._report_files_payload()

    def send_report(self, description: str, contact: str = "", website: str = "") -> dict:
        if _clean_text(website, 64):
            return {"ok": False, "code": "rejected", "message": "Report was rejected."}
        if self._report_sending:
            return {"ok": False, "code": "busy"}
        now = time.time()
        if self._last_report_sent and now - self._last_report_sent < REPORT_RATE_SECONDS:
            return {"ok": False, "code": "rate_limited", "message": "Please wait a moment before sending another report."}
        raw_desc = str(description or "")
        raw_contact = str(contact or "")
        if len(raw_desc) > 8000 or len(raw_contact) > 300:
            return {"ok": False, "code": "too_large", "message": "The report text is too long."}
        desc = _clean_text(raw_desc, 8000)
        contact_s = _clean_text(raw_contact, 300)
        self._report_sending = True
        try:
            report_text = self._build_report()
            attachments = []
            total = len(report_text.encode("utf-8")) + len(desc.encode("utf-8"))
            for f in self._report_files:
                total += int(f["size"])
            if total > REPORT_MAX_BYTES + 256 * 1024:
                return {"ok": False, "code": "too_large", "message": "The report and its attachments are too big."}
            reports = config.config_dir() / "reports"
            reports.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S")
            target = reports / f"report-{stamp}.json"
            suffix = 1
            while target.exists():
                suffix += 1
                target = reports / f"report-{stamp}-{suffix}.json"
            attach_dir = reports / f"attachments-{target.stem}"
            for f in self._report_files:
                src = Path(f["path"])
                item = {"name": f["name"], "size": f["size"]}
                try:
                    if src.is_file():
                        attach_dir.mkdir(parents=True, exist_ok=True)
                        safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", f["name"]) or "file"
                        dst = attach_dir / safe_name
                        shutil.copy2(src, dst)
                        item["stored"] = str(dst.name)
                except OSError:
                    pass
                attachments.append(item)
            payload = {
                "created": stamp,
                "description": desc,
                "contact": contact_s,
                "report": report_text,
                "attachments": attachments,
                "dry_run": True,
            }
            tmp = target.with_name(target.name + ".tmp")
            tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            os.replace(tmp, target)
            try:
                old = sorted(reports.glob("report-*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
                for stale in old[20:]:
                    try:
                        stale.unlink()
                    except OSError:
                        pass
                    stale_dir = reports / f"attachments-{stale.stem}"
                    if stale_dir.is_dir():
                        shutil.rmtree(stale_dir, ignore_errors=True)
            except OSError:
                pass
            self._last_report = ("", 0.0)
            self._last_report_sent = now
            with self._lock:
                self._prefs["last_report_sent"] = now
                self._save_persist_locked()
            return {"ok": True, "code": "sent", "dry_run": True, "file": target.name}
        except Exception as exc:
            _log("report failed:\n" + traceback.format_exc())
            return {"ok": False, "code": "collect", "message": str(exc)}
        finally:
            self._report_sending = False

    # ---- ranking (local OpenCode usage board; no remote server) ---------
    def _rank_state(self) -> dict:
        with self._lock:
            raw = self._prefs.get("ranking")
            if isinstance(raw, dict):
                return raw
        return {}

    def _rank_save(self, state: dict) -> None:
        with self._lock:
            self._prefs["ranking"] = state
            self._save_persist_locked()

    def _community_stats(self, usage: dict, week: bool, handle: str) -> dict:
        if week:
            bucket = usage.get("weeks", {}).get(_rank_week_key(), {})
            nocache = int(bucket.get("output", 0) or 0)
            cache = int(bucket.get("cache_read", 0) or 0)
            msgs = int(bucket.get("msgs", 0) or 0)
            hours = usage.get("hours") or [0] * 24
            peak = {"hour_utc": int(max(range(24), key=lambda h: hours[h]))} if any(hours) and (nocache or msgs) else None
        else:
            nocache = int(usage.get("output", 0) or 0)
            cache = int(usage.get("cache_read", 0) or 0)
            msgs = int(usage.get("msgs", 0) or 0)
            peak = None
        models = sorted((usage.get("models") or {}).items(), key=lambda kv: kv[1], reverse=True)[:5]
        return {
            "people": 1 if handle else 0,
            "nocache": nocache,
            "cache": cache,
            "msgs": msgs,
            "ips": int(self._total_hops),
            "models": [{"id": str(name)} for name, _ in models if name],
            "peak": peak,
            "record": {"output": int(usage.get("longest", 0) or 0), "handle": handle},
        }

    def rank_status(self) -> dict:
        state = self._rank_state()
        joined = bool(state.get("joined"))
        last_sync = float(state.get("last_sync", 0) or 0)
        return {
            "ok": True,
            "joined": joined,
            "handle": str(state.get("handle", "") or "") if joined else "",
            "paused": bool(state.get("paused", False)) if joined else False,
            "last_sync": last_sync if joined else 0,
            "last_result": str(state.get("last_result", "") or ""),
            "next_at": (last_sync + 300) if joined and last_sync else 0,
            "review": False,
        }

    def rank_board(self, kind: str = "nocache", period: str = "week") -> dict:
        kind = str(kind or "nocache")
        period = str(period or "week")
        if kind not in ("nocache", "cache", "ips"):
            kind = "nocache"
        if period not in ("week", "all"):
            period = "week"
        state = self._rank_state()
        joined = bool(state.get("joined"))
        handle = str(state.get("handle", "") or "") if joined else ""
        usage = self._usage()
        week = period == "week"
        comm = self._community_stats(usage, week, handle)
        comm_all = self._community_stats(usage, False, handle)
        if kind == "ips":
            value = comm["ips"]
        elif kind == "cache":
            value = comm["cache"]
        else:
            value = comm["nocache"]
        rows = []
        me = None
        if joined:
            rank = 1 if value > 0 else 0
            if rank:
                rows.append({"rank": rank, "handle": handle, "value": int(value)})
            me = {"handle": handle, "value": int(value), "rank": rank, "status": "ok"}
        return {
            "ok": True,
            "kind": kind,
            "period": period,
            "week": _rank_week_key(),
            "rows": rows,
            "total": len(rows),
            "me": me,
            "community": comm,
            "community_all": comm_all,
        }

    def rank_me(self) -> dict:
        state = self._rank_state()
        if not state.get("joined"):
            return {"ok": False, "code": "auth", "message": "This PC isn't in the ranking."}
        usage = self._usage()
        week = usage.get("weeks", {}).get(_rank_week_key(), {})
        now_ms = int(time.time() * 1000)
        devices = []
        for dev in state.get("devices", []) or []:
            if not isinstance(dev, dict):
                continue
            is_this = bool(dev.get("this"))
            devices.append({
                "id": str(dev.get("id", "")),
                "label": str(dev.get("label", "PC")),
                "last_seen": now_ms if is_this else int(dev.get("last_seen", 0) or 0),
                "this": is_this,
            })
        return {
            "ok": True,
            "handle": str(state.get("handle", "")),
            "status": "ok",
            "devices": devices,
            "totals": {"week": {"nocache": int(week.get("output", 0) or 0), "ips": int(self._total_hops)}},
            "handle_change_at": int(state.get("handle_change_at", 0) or 0),
        }

    def rank_stats(self) -> dict:
        usage = self._usage()
        msgs = int(usage.get("msgs", 0) or 0)
        if not usage.get("ok") or (msgs == 0 and self._total_hops == 0):
            return {"ok": True, "empty": True}
        days = usage.get("days") or {}
        hours = usage.get("hours") or [0] * 24
        models = usage.get("models") or {}
        # Streak of consecutive days with activity (today or yesterday may anchor it).
        streak = 0
        try:
            day_cursor = datetime.now(timezone.utc).date()
            if day_cursor.isoformat() not in days:
                day_cursor -= timedelta(days=1)
            while day_cursor.isoformat() in days:
                streak += 1
                day_cursor -= timedelta(days=1)
        except Exception:
            streak = 0
        duration_s = float(usage.get("duration_ms", 0) or 0) / 1000.0
        speed = round((usage.get("output", 0) or 0) / duration_s, 1) if duration_s > 0 else 0.0
        fav_hour = int(max(range(24), key=lambda h: hours[h])) if any(hours) else 0
        if 5 <= fav_hour < 11:
            hour_kind = "early"
        elif 11 <= fav_hour < 17:
            hour_kind = "office"
        elif 17 <= fav_hour < 22:
            hour_kind = "evening"
        else:
            hour_kind = "owl"
        cache_read = int(usage.get("cache_read", 0) or 0)
        inp = int(usage.get("input", 0) or 0)
        cache_pct = round(100.0 * cache_read / (cache_read + inp), 1) if (cache_read + inp) > 0 else 0.0
        fav_model = max(models.items(), key=lambda kv: kv[1])[0] if models else "—"
        best_day = {"date": "", "tokens": 0}
        if days:
            day_key, day_val = max(days.items(), key=lambda kv: kv[1])
            best_day = {"date": day_key, "tokens": int(day_val)}
        output = int(usage.get("output", 0) or 0)
        return {
            "ok": True,
            "empty": False,
            "hops": int(self._total_hops),
            "good_hops": int(self._total_hops),
            "streak": int(streak),
            "days_active": len(days),
            "speed": speed,
            "longest": int(usage.get("longest", 0) or 0),
            "hour_kind": hour_kind,
            "fav_hour": fav_hour,
            "cache_pct": cache_pct,
            "fav_model": fav_model,
            "best_day": best_day,
            "quijotes": round(output / 500000.0, 1),
            "msgs": msgs,
        }

    def rank_join(self, handle: str) -> dict:
        state = self._rank_state()
        if state.get("joined"):
            return {"ok": False, "code": "already", "message": "This PC is already in the ranking."}
        clean, err = _validate_handle(handle)
        if err:
            return {"ok": False, "code": err, "message": "Nickname is not valid."}
        now = time.time()
        device_id = "pc-" + hashlib.sha1(f"{os.getpid()}-{time.time_ns()}".encode()).hexdigest()[:10]
        label = (os.environ.get("COMPUTERNAME") or "PC").strip()[:32] or "PC"
        state = {
            "joined": True,
            "handle": clean,
            "paused": False,
            "joined_at": now,
            "last_sync": now,
            "last_result": "ok",
            "handle_change_at": 0,
            "devices": [{"id": device_id, "label": label, "last_seen": int(now * 1000), "this": True}],
            "history": {},
        }
        self._rank_save(state)
        return {"ok": True, "handle": clean, "message": "Joined the local ranking."}

    def rank_leave(self) -> dict:
        with self._lock:
            self._prefs.pop("ranking", None)
            self._rank_link_code = None
            self._save_persist_locked()
        return {"ok": True, "message": ""}

    def rank_sync(self) -> dict:
        state = self._rank_state()
        if not state.get("joined"):
            return {"ok": False, "code": "auth", "message": "This PC isn't in the ranking."}
        if state.get("paused"):
            return {"ok": False, "code": "off", "message": "Uploads are paused on this PC."}
        usage = self._usage()
        week_key = _rank_week_key()
        week = usage.get("weeks", {}).get(week_key, {})
        now = time.time()
        accepted = {
            "nocache": int(week.get("output", 0) or 0),
            "cache": int(week.get("cache_read", 0) or 0),
            "msgs": int(week.get("msgs", 0) or 0),
            "ips": int(self._total_hops),
        }
        state["last_sync"] = now
        state["last_result"] = "ok"
        now_ms = int(now * 1000)
        for dev in state.get("devices", []) or []:
            if isinstance(dev, dict) and dev.get("this"):
                dev["last_seen"] = now_ms
        history = state.get("history") if isinstance(state.get("history"), dict) else {}
        history[week_key] = dict(accepted, synced_at=now)
        for old_key in sorted(history)[:-16]:
            history.pop(old_key, None)
        state["history"] = history
        self._rank_save(state)
        return {"ok": True, "accepted": accepted}

    def rank_pause(self, paused: bool) -> dict:
        state = self._rank_state()
        if not state.get("joined"):
            return {"ok": False, "code": "auth", "message": "This PC isn't in the ranking."}
        state["paused"] = bool(paused)
        self._rank_save(state)
        return {"ok": True, "paused": bool(paused)}

    def rank_set_handle(self, handle: str) -> dict:
        state = self._rank_state()
        if not state.get("joined"):
            return {"ok": False, "code": "auth", "message": "This PC isn't in the ranking."}
        clean, err = _validate_handle(handle)
        if err:
            return {"ok": False, "code": err, "message": "Nickname is not valid."}
        now_ms = int(time.time() * 1000)
        if clean == str(state.get("handle", "")):
            return {"ok": True, "handle": clean, "handle_change_at": int(state.get("handle_change_at", 0) or 0)}
        wait_until = int(state.get("handle_change_at", 0) or 0)
        if wait_until and now_ms < wait_until:
            return {"ok": False, "code": "handle_wait", "message": "You can change your nickname once every 7 days."}
        state["handle"] = clean
        state["handle_change_at"] = now_ms + RANK_HANDLE_WAIT * 1000
        self._rank_save(state)
        return {"ok": True, "handle": clean, "handle_change_at": state["handle_change_at"]}

    def rank_remove_device(self, device_id: str) -> dict:
        state = self._rank_state()
        if not state.get("joined"):
            return {"ok": False, "code": "auth", "message": "This PC isn't in the ranking."}
        did = str(device_id or "")
        devices = [d for d in (state.get("devices", []) or []) if isinstance(d, dict)]
        target = next((d for d in devices if str(d.get("id")) == did), None)
        if target is None or target.get("this"):
            return {"ok": False, "code": "device_unknown", "message": "That PC isn't linked to your account."}
        state["devices"] = [d for d in devices if str(d.get("id")) != did]
        self._rank_save(state)
        return {"ok": True, "message": "PC unlinked."}

    def rank_link_start(self) -> dict:
        state = self._rank_state()
        if not state.get("joined"):
            return {"ok": False, "code": "auth", "message": "This PC isn't in the ranking."}
        code = f"{random.randint(0, 999999):06d}"
        self._rank_link_code = (code, time.time() + 120.0)
        return {"ok": True, "code": code, "expires_in": 120}

    def rank_link_claim(self, code: str) -> dict:
        want = re.sub(r"\D+", "", str(code or ""))[:6]
        current = self._rank_link_code
        if not want or not current or current[0] != want or time.time() > current[1]:
            if current and time.time() > current[1]:
                self._rank_link_code = None
            return {"ok": False, "code": "code_bad", "message": "That code isn't valid or has expired."}
        state = self._rank_state()
        if not state.get("joined"):
            return {"ok": False, "code": "auth", "message": "This PC isn't in the ranking."}
        devices = [d for d in (state.get("devices", []) or []) if isinstance(d, dict)]
        if len(devices) >= 5:
            return {"ok": False, "code": "devices_full", "message": "Your account already has 5 PCs."}
        now = time.time()
        dev_id = "pc-" + hashlib.sha1(f"linked-{now}-{os.getpid()}".encode()).hexdigest()[:10]
        label = "Linked PC"
        devices.append({"id": dev_id, "label": label, "last_seen": int(now * 1000), "this": False})
        state["devices"] = devices
        self._rank_save(state)
        self._rank_link_code = None
        return {"ok": True, "handle": str(state.get("handle", "")), "message": "PC linked."}

    # ---- window frame ---------------------------------------------------
    def win_begin(self, kind: str = "move") -> dict:
        return self._frame.begin(str(kind))

    def win_step(self) -> dict:
        self._frame.step()
        return {"maximized": self._frame._maximized}

    def win_end(self) -> dict:
        return self._frame.end()

    def win_minimize(self) -> dict:
        return self._frame.minimize()

    def win_toggle_maximize(self) -> dict:
        return self._frame.toggle_maximize()

    def win_close(self) -> dict:
        self.quit_app()
        return {"ok": True}


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def run(engine) -> int:
    api = Api(engine)
    html = _build_ui_html(api._theme)
    window = webview.create_window(
        WINDOW_TITLE,
        html=html,
        js_api=api,
        width=1180,
        height=680,
        min_size=(MIN_CLIENT_W, MIN_CLIENT_H),
        background_color=BACKGROUND,
        text_select=True,
        frameless=True,
        easy_drag=False,
        shadow=True,
    )
    api._window = window
    window.events.shown += _enable_dark_titlebar
    engine.start()
    try:
        webview.start(gui="edgechromium", debug=os.environ.get("KEVINHOP_DEBUG") == "1")
    finally:
        api._stop.set()
        api._force_egress.set()
        engine.shutdown()
    return 0
