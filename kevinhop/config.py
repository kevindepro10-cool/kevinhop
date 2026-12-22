"""Config load/save. Defaults are merged under whatever is on disk."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path

APP = "openhop"

DEFAULTS = {
    "warp": {
        "cli": "",
        "proxy_port": 40000,
        "prefer_proxy_mode": True,
        "connect_timeout": 45,
        "hop_cooldown": 20,
        "verify_attempts": 3,
        "verify_delay": 3.0,
    },
    "opencode": {
        "command": "opencode",
        "window_title": "OpenCode",
        "log_dirs": [
            "~/.local/share/opencode/log",
            "~/.opencode/log",
            "~/.cache/opencode/log",
            "%LOCALAPPDATA%/opencode/log",
            "%APPDATA%/opencode/log",
        ],
        "launch_env_proxy": True,
    },
    "watcher": {
        "poll_interval": 0.5,
        "debounce": 12.0,
        "patterns": [
            "free limit",
            "limit reached",
            "usage limit",
            "quota exceeded",
            "rate limit",
            "too many requests",
        ],
    },
    "sender": {
        "method": "keys",
        "text": "continue",
        "api_url": "",
        "api_payload": {},
        "api_timeout": 15,
    },
    "compress": {
        "command": "/compact",
        "auto_continue": True,
        "continue_text": "weiter",
        "post_delay": 6.0,
        "restart_desktop": False,
        "desktop_exe": "OpenCode.exe",
    },
    "tokens": {
        "context_limit": 200000,
        "compact_at": 170000,
    },
    "plan": {
        "override": "auto",
        "usage_url": "",
        "refresh_seconds": 60,
    },
}


def config_dir() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return base / APP


def config_path() -> Path:
    return config_dir() / "config.json"


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load() -> dict:
    path = config_path()
    if not path.exists():
        save(DEFAULTS)
        return copy.deepcopy(DEFAULTS)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return copy.deepcopy(DEFAULTS)
    if not isinstance(data, dict):
        return copy.deepcopy(DEFAULTS)
    return _merge(DEFAULTS, data)


def save(cfg: dict) -> Path:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return path


def expand(value: str) -> str:
    return os.path.expanduser(os.path.expandvars(value))
