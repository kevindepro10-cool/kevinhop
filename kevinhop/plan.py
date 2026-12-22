"""OpenCode plan detection and honest limit/quota tracking.

This module never logs, stores or returns API keys. It only reports whether a
key exists, what the official usage endpoint answered, and a sanitized error.

Automatic IP rotation on usage limits is intentionally not part of the plan
policy: kevin hop observes, explains and notifies instead.
"""

from __future__ import annotations

import copy
import json
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib import error as urlerror
from urllib import request as urlrequest

from . import __version__

PLAN_IDS = ("free", "go", "go_plus", "go_teams", "unlimited", "unknown")
PAID_PLANS = frozenset({"go", "go_plus", "go_teams", "unlimited"})
OVERRIDES = ("auto", "free", "go", "go_plus", "go_teams", "unlimited")
PLAN_LABELS = {
    "free": "Free",
    "go": "OpenCode Go",
    "go_plus": "OpenCode Go Plus",
    "go_teams": "OpenCode Go Teams",
    "unlimited": "Unlimited / paid",
    "unknown": "Unknown",
}
USAGE_URL_DEFAULT = "https://opencode.ai/inference/go/v1/usage"
USAGE_WINDOWS = ("rolling", "weekly", "monthly")
LIMIT_KINDS = ("free_limit", "go_usage", "rate_limit", "quota", "unknown")

_LIMITED_STATUSES = frozenset({
    "limit_reached", "limited", "exceeded", "blocked", "over_limit",
    "over_limit_reached", "quota_exceeded", "rate_limited", "exhausted",
})

_BENIGN_LIMIT = re.compile(
    r"x-ratelimit|rate[-_ ]?limit[-_ ]?(?:headers?|remaining|reset|limit)|"
    r"retry-after header|limit reached in \d+\s*(?:ms|s)\b",
    re.I,
)
_ERROR_HINT = re.compile(
    r"error|failed|failure|reached|exceeded|limited|too many|429|quota|"
    r"insufficient|blocked|denied|exhausted",
    re.I,
)

_ALIASES = {
    "detect": "auto",
    "open_code_go": "go",
    "opencode_go": "go",
    "goplus": "go_plus",
    "teams": "go_teams",
    "paid": "unlimited",
    "pro": "unlimited",
}


def normalize_override(value: object) -> str:
    v = str(value or "auto").strip().lower().replace("-", "_").replace(" ", "_")
    v = _ALIASES.get(v, v)
    return v if v in OVERRIDES else "auto"


def sanitize_message(text: object) -> str:
    clean = " ".join(str(text or "").split())
    clean = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._\-]+", r"\1[redacted]", clean)
    clean = re.sub(r"\bsk-[A-Za-z0-9_\-]{6,}", "[redacted-key]", clean)
    clean = re.sub(r"(?i)(api[_ -]?key\s*[=:]\s*)[^\s,;]+", r"\1[redacted]", clean)
    return clean[:300]


def _empty_usage() -> dict:
    return {
        "available": False,
        "rolling": None,
        "weekly": None,
        "monthly": None,
        "limited": False,
    }


def _empty_limit() -> dict:
    return {
        "active": False,
        "kind": "",
        "message": "",
        "at": 0.0,
        "resets_at": 0,
        "count": 0,
        "source": "",
        "plan_at_event": "",
    }


def _parse_time(value: object) -> int:
    if value is None or value == "":
        return 0
    if isinstance(value, (int, float)):
        num = float(value)
        if num <= 0:
            return 0
        if num > 1_000_000_000_000:
            num /= 1000.0
        return int(num)
    text = str(value).strip()
    if not text:
        return 0
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return _parse_time(float(text))
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp())
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return int(datetime.strptime(text, fmt).replace(tzinfo=timezone.utc).timestamp())
        except ValueError:
            continue
    return 0


def _normalize_window(raw: object) -> dict | None:
    if not isinstance(raw, dict):
        return None
    status = str(raw.get("status") or "").strip().lower()
    percent = raw.get("percent")
    if percent is None:
        percent = raw.get("used_percent", raw.get("usage_percent", 0))
    try:
        pct = float(percent or 0)
    except (TypeError, ValueError):
        pct = 0.0
    pct = max(0.0, min(100.0, pct))
    resets = _parse_time(
        raw.get("resetsAt")
        or raw.get("resets_at")
        or raw.get("reset_at")
        or raw.get("resets")
    )
    limited = status in _LIMITED_STATUSES or pct >= 100.0
    if limited and (not status or status == "ok"):
        status = "limit_reached"
    return {
        "status": status or "ok",
        "percent": round(pct, 1),
        "resets_at": resets,
        "limited": bool(limited),
    }


def parse_usage(data: object) -> dict:
    usage = _empty_usage()
    if not isinstance(data, dict):
        return usage
    block = data.get("usage") if isinstance(data.get("usage"), dict) else data
    aliases = {
        "rolling": ("rolling", "five_hour", "5h", "rolling_5h"),
        "weekly": ("weekly", "week"),
        "monthly": ("monthly", "month"),
    }
    found = False
    for key, names in aliases.items():
        for name in names:
            win = _normalize_window(block.get(name))
            if win:
                usage[key] = win
                found = True
                break
    usage["available"] = found
    usage["limited"] = any(usage[k] and usage[k]["limited"] for k in USAGE_WINDOWS)
    return usage


def probe_usage(key: str, url: str = "", timeout: float = 8.0) -> dict:
    endpoint = (url or os.environ.get("KEVIN_HOP_USAGE_URL") or USAGE_URL_DEFAULT).strip()
    req = urlrequest.Request(
        endpoint,
        headers={
            "Authorization": f"Bearer {key}",
            "Accept": "application/json",
            "User-Agent": f"kevin-hop/{__version__}",
        },
    )
    try:
        with urlrequest.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(512 * 1024)
            data = json.loads(raw.decode("utf-8", "replace"))
        return {
            "http": int(getattr(resp, "status", 200) or 200),
            "ok": True,
            "usage": parse_usage(data),
            "error": "",
            "code": "",
        }
    except urlerror.HTTPError as exc:
        body = ""
        try:
            body = exc.read(64 * 1024).decode("utf-8", "replace")
        except Exception:
            pass
        code = ""
        message = ""
        try:
            parsed = json.loads(body)
            err = parsed.get("error") if isinstance(parsed, dict) else {}
            if isinstance(err, dict):
                code = str(err.get("code") or "")
                message = str(err.get("message") or "")
        except Exception:
            pass
        finally:
            try:
                exc.close()
            except Exception:
                pass
        return {
            "http": int(exc.code or 0),
            "ok": False,
            "usage": None,
            "error": sanitize_message(message),
            "code": code,
        }
    except Exception as exc:
        return {
            "http": 0,
            "ok": False,
            "usage": None,
            "error": sanitize_message(f"{type(exc).__name__}: {exc}"),
            "code": "network_error",
        }


def _auth_paths() -> list[Path]:
    override = os.environ.get("KEVIN_HOP_OPENCODE_DIR")
    if override:
        return [Path(override).expanduser() / "auth.json"]
    paths: list[Path] = []
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg:
        paths.append(Path(xdg) / "opencode" / "auth.json")
    paths.append(Path.home() / ".local" / "share" / "opencode" / "auth.json")
    appdata = os.environ.get("APPDATA")
    if appdata:
        paths.append(Path(appdata) / "opencode" / "auth.json")
    return paths


def read_api_key() -> str:
    """Read the local OpenCode API key. Never log the returned value."""
    for path in _auth_paths():
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        entry = data.get("opencode")
        if isinstance(entry, str) and entry.strip():
            return entry.strip()
        if isinstance(entry, dict):
            for field in ("key", "token", "api_key", "access_token"):
                val = entry.get(field)
                if isinstance(val, str) and val.strip():
                    return val.strip()
    return ""


def classify_limit_line(line: str) -> str:
    """Return a limit kind for a real OpenCode limit line, else an empty string."""
    low = str(line or "").strip().lower()
    if not low or _BENIGN_LIMIT.search(low):
        return ""
    if "free models work" in low or "subscribe to opencode go" in low:
        return "free_limit"
    if "free" in low and any(x in low for x in ("usage limit", "limit reached", "limit exceeded", "quota")):
        return "free_limit"
    if "free" in low and "limit" in low and _ERROR_HINT.search(low):
        return "free_limit"
    if any(
        x in low
        for x in (
            "go usage", "go limit", "rolling limit", "weekly limit",
            "monthly limit", "plan limit", "subscription limit",
        )
    ):
        return "go_usage"
    if "usage limit" in low and "free" not in low and _ERROR_HINT.search(low):
        return "go_usage"
    if "too many requests" in low or "ratelimited" in low or "rate_limited" in low:
        return "rate_limit"
    if ("rate limit" in low or "rate-limit" in low or re.search(r"\b429\b", low)) and _ERROR_HINT.search(low):
        return "rate_limit"
    if any(
        x in low
        for x in (
            "quota exceeded", "insufficient quota", "insufficient balance",
            "out of credits", "credit balance", "quota reached", "quota limit",
        )
    ):
        return "quota"
    if "limit reached" in low or "limit exceeded" in low or "exceeded your" in low:
        return "unknown"
    return ""


class PlanManager:
    def __init__(self, cfg: dict | None = None):
        self._lock = threading.RLock()
        self._refresh_lock = threading.Lock()
        self._cfg = cfg if isinstance(cfg, dict) else {}
        block = self._plan_cfg()
        self._override = normalize_override(block.get("override", "auto"))
        self._usage_url = str(block.get("usage_url") or "").strip()
        self._refresh_seconds = 60
        try:
            self._refresh_seconds = max(15, min(3600, int(float(block.get("refresh_seconds", 60)))))
        except (TypeError, ValueError):
            pass
        self._plan = "unknown"
        self._source = "startup"
        self._key_present = False
        self._key_status = "unknown"
        self._usage = _empty_usage()
        self._usage_error = ""
        self._checked_at = 0.0
        self._last_attempt = 0.0
        self._limit = _empty_limit()

    def _plan_cfg(self) -> dict:
        block = self._cfg.get("plan")
        if not isinstance(block, dict):
            block = {}
            self._cfg["plan"] = block
        return block

    @property
    def override(self) -> str:
        with self._lock:
            return self._override

    @property
    def refresh_seconds(self) -> int:
        with self._lock:
            return self._refresh_seconds

    @property
    def plan(self) -> str:
        with self._lock:
            return self._plan

    def refreshing(self) -> bool:
        return self._refresh_lock.locked()

    def set_override(self, value: object) -> str:
        normalized = normalize_override(value)
        with self._lock:
            self._override = normalized
            self._plan_cfg()["override"] = normalized
            self._checked_at = 0.0
        return normalized

    def set_refresh_seconds(self, seconds: object) -> int:
        try:
            secs = int(float(seconds))
        except (TypeError, ValueError):
            secs = 60
        secs = max(15, min(3600, secs))
        with self._lock:
            self._refresh_seconds = secs
            self._plan_cfg()["refresh_seconds"] = secs
        return secs

    def clear_limit(self) -> None:
        with self._lock:
            if self._limit.get("active"):
                self._limit["active"] = False
                self._limit["cleared_at"] = time.time()

    # ---- limit tracking -------------------------------------------------
    def _next_reset_locked(self, kind: str, now: float) -> int:
        if kind == "free_limit":
            dt = datetime.fromtimestamp(now, timezone.utc)
            target = dt.replace(hour=1, minute=5, second=0, microsecond=0)
            if target <= dt:
                target += timedelta(days=1)
            return int(target.timestamp())
        if kind in ("go_usage", "quota"):
            usage = self._usage
            resets: list[int] = []
            for key in USAGE_WINDOWS:
                win = usage.get(key)
                if isinstance(win, dict) and win.get("limited"):
                    r = int(win.get("resets_at") or 0)
                    if r > now:
                        resets.append(r)
            if resets:
                return min(resets)
            dt = datetime.fromtimestamp(now, timezone.utc)
            days = (7 - dt.weekday()) % 7
            target = (dt + timedelta(days=days)).replace(hour=0, minute=0, second=0, microsecond=0)
            if target <= dt:
                target += timedelta(days=7)
            return int(target.timestamp())
        if kind == "rate_limit":
            return int(now + 60)
        return 0

    def _expire_limit_locked(self, now: float) -> None:
        lim = self._limit
        if not lim.get("active"):
            return
        resets = float(lim.get("resets_at") or 0)
        kind = lim.get("kind")
        if not resets or now < resets or kind not in ("free_limit", "go_usage", "quota"):
            return
        if kind == "go_usage" and self._usage.get("available") and self._usage.get("limited"):
            return
        lim["active"] = False
        lim["cleared_at"] = now

    def _apply_usage_limit_locked(self) -> None:
        now = time.time()
        usage = self._usage
        plan_id = self._plan
        lim = self._limit
        if usage.get("available") and usage.get("limited") and plan_id in PAID_PLANS:
            resets: list[int] = []
            for key in USAGE_WINDOWS:
                win = usage.get(key)
                if isinstance(win, dict) and win.get("limited"):
                    r = int(win.get("resets_at") or 0)
                    if r > now:
                        resets.append(r)
            reset_at = min(resets) if resets else 0
            if lim.get("active") and lim.get("kind") == "go_usage" and lim.get("source") == "log":
                if reset_at and not lim.get("resets_at"):
                    lim["resets_at"] = reset_at
                return
            self._limit = {
                "active": True,
                "kind": "go_usage",
                "message": "OpenCode Go usage window limit reached (official usage API).",
                "at": float(lim.get("at") or now) if lim.get("active") else now,
                "resets_at": reset_at,
                "count": int(lim.get("count") or 0),
                "source": "usage",
                "plan_at_event": plan_id,
            }
            return
        if usage.get("available") and not usage.get("limited"):
            if lim.get("active") and lim.get("kind") == "go_usage":
                lim["active"] = False
                lim["cleared_at"] = now

    def record_limit(self, kind: str, message: str = "") -> dict:
        kind = kind if kind in LIMIT_KINDS else "unknown"
        clean = sanitize_message(message)
        now = time.time()
        with self._lock:
            self._expire_limit_locked(now)
            resets = self._next_reset_locked(kind, now)
            lim = self._limit
            self._limit = {
                "active": True,
                "kind": kind,
                "message": clean,
                "at": now,
                "resets_at": resets,
                "count": int(lim.get("count") or 0) + 1,
                "source": "log",
                "plan_at_event": self._plan,
            }
            return dict(self._limit)

    # ---- official usage refresh ----------------------------------------
    def refresh(self, force: bool = False) -> dict:
        with self._lock:
            now = time.time()
            if not force and self._checked_at and now - self._checked_at < self._refresh_seconds:
                return self.state()
            if not force and self._last_attempt and now - self._last_attempt < 2.0:
                return self.state()
        if not self._refresh_lock.acquire(blocking=False):
            return self.state()
        try:
            with self._lock:
                now = time.time()
                self._last_attempt = now
                override = self._override
                url = self._usage_url
                prev_plan = self._plan
                prev_source = self._source
                prev_usage = copy.deepcopy(self._usage)

            key = read_api_key()
            key_present = bool(key)
            plan_id = prev_plan
            source = prev_source
            key_status = "missing"
            usage = _empty_usage()
            usage_error = ""

            if override == "free":
                plan_id, source, key_status = "free", "manual", "manual"
            elif override == "unlimited":
                plan_id, source = "unlimited", "manual"
                key_status = "manual" if key_present else "missing"
            elif not key_present:
                if override != "auto":
                    plan_id, source, key_status = override, "manual", "missing"
                else:
                    plan_id, source, key_status = "unknown", "auth", "missing"
            else:
                res = probe_usage(key, url=url)
                http = int(res.get("http") or 0)
                if res.get("ok"):
                    usage = res.get("usage") or _empty_usage()
                    key_status = "valid"
                    if override != "auto":
                        plan_id, source = override, "manual"
                    else:
                        plan_id, source = "go", "api"
                else:
                    err = sanitize_message(res.get("error") or "")
                    code = str(res.get("code") or "")
                    low = (err + " " + code).lower()
                    if http == 403 or "entitlement" in low or "no subscription" in low or "not subscribed" in low:
                        key_status = "no_subscription"
                        if override != "auto":
                            plan_id, source = override, "manual"
                        else:
                            plan_id, source = "free", "api"
                        usage_error = "No OpenCode Go subscription is linked to this API key."
                    elif http == 401:
                        key_status = "expired" if ("expired" in low or "api_key_expired" in low) else "invalid"
                        if override != "auto":
                            plan_id, source = override, "manual"
                        else:
                            plan_id, source = "unknown", "api"
                        usage_error = err or ("API key expired." if key_status == "expired" else "API key rejected.")
                    else:
                        key_status = "unknown"
                        if override != "auto":
                            plan_id, source = override, "manual"
                        elif prev_plan in PAID_PLANS and prev_source in ("api", "manual"):
                            plan_id, source = prev_plan, prev_source
                        else:
                            plan_id, source = "unknown", "network"
                        if prev_usage.get("available"):
                            usage = prev_usage
                        usage_error = err or "Usage check failed."

            with self._lock:
                self._plan = plan_id
                self._source = source
                self._key_present = key_present
                self._key_status = key_status
                self._usage = usage
                self._usage_error = usage_error
                self._apply_usage_limit_locked()
                self._expire_limit_locked(time.time())
                self._checked_at = time.time()
            return self.state()
        finally:
            self._refresh_lock.release()

    def _summary_locked(self, plan_id: str, lim: dict) -> str:
        label = PLAN_LABELS.get(plan_id, "Unknown")
        if lim.get("active"):
            kind = str(lim.get("kind") or "unknown")
            if kind == "free_limit":
                return "Free limit reached - wait for the daily reset or pick another option in OpenCode."
            if kind == "go_usage":
                return "OpenCode Go usage limit reached - wait for the reset or switch options in OpenCode."
            if kind == "rate_limit":
                return "OpenCode rate limit reported - wait a moment and try again."
            if kind == "quota":
                return "OpenCode quota reached - check your plan or balance in OpenCode."
            return "OpenCode limit reported - check OpenCode for details."
        return f"{label} plan - automatic IP rotation on limits is off."

    def _hint_locked(self, plan_id: str) -> str:
        if plan_id in PAID_PLANS:
            return (
                f"{PLAN_LABELS.get(plan_id, 'Paid')} detected. Quota is read from the official "
                "usage API when available; automatic WARP hops on limits are off."
            )
        if plan_id == "free":
            return (
                "Free plan detected. Limits are shown honestly; automatic WARP hops on limits are off. "
                "You can still hop manually."
            )
        return (
            "Plan not detected yet. Pick your plan manually if needed; automatic WARP hops on limits are off."
        )

    def state(self) -> dict:
        with self._lock:
            self._expire_limit_locked(time.time())
            plan_id = self._plan
            lim = dict(self._limit)
            return {
                "plan": plan_id,
                "label": PLAN_LABELS.get(plan_id, "Unknown"),
                "paid": plan_id in PAID_PLANS,
                "free": plan_id == "free",
                "unlimited": plan_id == "unlimited",
                "source": self._source,
                "override": self._override,
                "override_active": self._override != "auto",
                "key_present": bool(self._key_present),
                "key_status": self._key_status,
                "checked_at": float(self._checked_at),
                "refresh_seconds": int(self._refresh_seconds),
                "usage": copy.deepcopy(self._usage),
                "usage_error": self._usage_error,
                "limit": lim,
                "limit_active": bool(lim.get("active")),
                "auto_hop": False,
                "hop_policy": "manual",
                "summary": self._summary_locked(plan_id, lim),
                "hint": self._hint_locked(plan_id),
            }
