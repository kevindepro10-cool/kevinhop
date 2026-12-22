"""Plan-aware handling tests: temp APPDATA, mocked usage API, synthetic logs."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import threading
import time
import types
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kevinhop import config, engine as engine_mod, plan, webui  # noqa: E402

_REAL_APPDATA = os.environ.get("APPDATA", "")
_REAL_SETTINGS = Path(_REAL_APPDATA) / "openhop" / "app_settings.json" if _REAL_APPDATA else None
_REAL_HASH = None
if _REAL_SETTINGS and _REAL_SETTINGS.is_file():
    _REAL_HASH = hashlib.sha256(_REAL_SETTINGS.read_bytes()).hexdigest()


class _Handler(BaseHTTPRequestHandler):
    seen_auth: list[str] = []

    def log_message(self, fmt, *args):  # keep test output quiet
        return

    def do_GET(self):
        type(self).seen_auth.append(self.headers.get("Authorization", ""))
        path = self.path.split("?", 1)[0]
        if path == "/usage-ok":
            self._json(200, {
                "usage": {
                    "rolling": {"status": "ok", "percent": 25, "resetsAt": "2030-01-01T00:00:00Z"},
                    "weekly": {"status": "ok", "percent": 40, "resetsAt": "2030-01-07T00:00:00Z"},
                    "monthly": {"status": "ok", "percent": 60, "resetsAt": "2030-02-01T00:00:00Z"},
                }
            })
        elif path == "/usage-limited":
            self._json(200, {
                "usage": {
                    "rolling": {"status": "limit_reached", "percent": 100, "resetsAt": "2030-01-01T05:00:00Z"},
                    "weekly": {"status": "ok", "percent": 50, "resetsAt": "2030-01-07T00:00:00Z"},
                    "monthly": {"status": "ok", "percent": 60, "resetsAt": "2030-02-01T00:00:00Z"},
                }
            })
        elif path == "/usage-403":
            self._json(403, {
                "error": {
                    "type": "EntitlementError",
                    "code": "EntitlementError",
                    "message": "No Go subscription for this account.",
                }
            })
        elif path == "/usage-401":
            self._json(401, {
                "error": {
                    "type": "authentication_error",
                    "code": "api_key_expired",
                    "message": "This API key has expired. Create a new API key in OpenCode Console.",
                }
            })
        elif path == "/usage-500":
            self._json(500, {"error": {"type": "server_error", "message": "upstream failed"}})
        else:
            self._json(404, {"error": {"type": "not_found", "message": "nope"}})

    def _json(self, code: int, payload: dict):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class PlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.old_env = {k: os.environ.get(k) for k in ("APPDATA", "KEVIN_HOP_OPENCODE_DIR", "KEVIN_HOP_USAGE_URL")}
        os.environ["APPDATA"] = str(self.tmp_path / "appdata")
        self.opencode_dir = self.tmp_path / "opencode"
        self.opencode_dir.mkdir(parents=True, exist_ok=True)
        os.environ["KEVIN_HOP_OPENCODE_DIR"] = str(self.opencode_dir)
        os.environ.pop("KEVIN_HOP_USAGE_URL", None)
        _Handler.seen_auth.clear()

    def tearDown(self):
        for key, value in self.old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    def write_key(self, key: str = "sk-test-secret-key-123456"):
        (self.opencode_dir / "auth.json").write_text(
            json.dumps({"opencode": {"type": "api", "key": key}}), encoding="utf-8"
        )

    def manager(self, path: str = "/usage-ok", override: str = "auto") -> plan.PlanManager:
        cfg = {"plan": {"override": override, "usage_url": self.url(path), "refresh_seconds": 60}}
        return plan.PlanManager(cfg)

    # ---- classification ------------------------------------------------
    def test_classify_limit_lines(self):
        free_line = (
            'timestamp=2026-12-22T10:00:00.000Z level=ERROR run=abc message="Failed to drain Session" '
            'cause="AI.Error: Free usage limit reached. Free models work in OpenCode '
            '(https://opencode.ai/docs/zen) - subscribe to OpenCode Go for more."'
        )
        self.assertEqual(plan.classify_limit_line(free_line), "free_limit")
        self.assertEqual(plan.classify_limit_line("AI.Error: rolling limit reached for Go"), "go_usage")
        self.assertEqual(plan.classify_limit_line("AI.Error: weekly limit exceeded"), "go_usage")
        self.assertEqual(plan.classify_limit_line("HTTP 429 Too Many Requests"), "rate_limit")
        self.assertEqual(plan.classify_limit_line("AI.Error: rate limit reached"), "rate_limit")
        self.assertEqual(plan.classify_limit_line("AI.Error: quota exceeded"), "quota")
        self.assertEqual(plan.classify_limit_line("AI.Error: insufficient balance"), "quota")
        self.assertEqual(plan.classify_limit_line("GET /x 200 x-ratelimit-remaining: 5"), "")
        self.assertEqual(plan.classify_limit_line("rate limit headers parsed"), "")
        self.assertEqual(plan.classify_limit_line("Free limit card shown in UI"), "")
        self.assertEqual(plan.classify_limit_line("request completed in 12ms"), "")

    # ---- plan detection -------------------------------------------------
    def test_403_is_free_and_never_exposes_key(self):
        self.write_key()
        pm = self.manager("/usage-403")
        st = pm.refresh(force=True)
        self.assertEqual(st["plan"], "free")
        self.assertEqual(st["source"], "api")
        self.assertEqual(st["key_status"], "no_subscription")
        self.assertTrue(st["key_present"])
        self.assertFalse(st["auto_hop"])
        self.assertFalse(st["usage"]["available"])
        dumped = json.dumps(st)
        self.assertNotIn("sk-test-secret-key-123456", dumped)
        self.assertIn("Bearer sk-test-secret-key-123456", _Handler.seen_auth[-1])

    def test_200_is_go_with_official_usage(self):
        self.write_key()
        pm = self.manager("/usage-ok")
        st = pm.refresh(force=True)
        self.assertEqual(st["plan"], "go")
        self.assertEqual(st["source"], "api")
        self.assertEqual(st["key_status"], "valid")
        self.assertTrue(st["usage"]["available"])
        self.assertFalse(st["usage"]["limited"])
        self.assertEqual(st["usage"]["rolling"]["percent"], 25.0)
        self.assertGreater(st["usage"]["rolling"]["resets_at"], 1_800_000_000)
        self.assertEqual(st["usage"]["weekly"]["percent"], 40.0)
        self.assertEqual(st["usage"]["monthly"]["percent"], 60.0)
        self.assertFalse(st["auto_hop"])
        self.assertFalse(st["limit_active"])
        self.assertNotIn("sk-test-secret-key-123456", json.dumps(st))

    def test_usage_limit_sets_go_limit_with_reset(self):
        self.write_key()
        pm = self.manager("/usage-limited")
        st = pm.refresh(force=True)
        self.assertEqual(st["plan"], "go")
        self.assertTrue(st["limit_active"])
        self.assertEqual(st["limit"]["kind"], "go_usage")
        self.assertEqual(st["limit"]["source"], "usage")
        self.assertEqual(st["limit"]["resets_at"], 1_893_474_000)  # 2030-01-01T05:00:00Z

    def test_expired_key_is_unknown_with_honest_error(self):
        self.write_key()
        pm = self.manager("/usage-401")
        st = pm.refresh(force=True)
        self.assertEqual(st["plan"], "unknown")
        self.assertEqual(st["key_status"], "expired")
        self.assertIn("expired", st["usage_error"].lower())
        self.assertNotIn("sk-test-secret-key-123456", json.dumps(st))

    def test_no_key_unknown_and_manual_overrides(self):
        pm = self.manager("/usage-403")
        st = pm.refresh(force=True)
        self.assertEqual(st["plan"], "unknown")
        self.assertFalse(st["key_present"])
        self.assertEqual(st["key_status"], "missing")

        self.assertEqual(pm.set_override("unlimited"), "unlimited")
        st = pm.refresh(force=True)
        self.assertEqual(st["plan"], "unlimited")
        self.assertEqual(st["source"], "manual")
        self.assertTrue(st["paid"])
        self.assertFalse(st["auto_hop"])

        self.write_key()
        st = pm.refresh(force=True)
        self.assertEqual(st["plan"], "unlimited")
        self.assertEqual(st["source"], "manual")

        pm.set_override("free")
        st = pm.refresh(force=True)
        self.assertEqual(st["plan"], "free")
        self.assertEqual(st["source"], "manual")

    def test_manual_go_override_survives_403(self):
        self.write_key()
        pm = self.manager("/usage-403", override="go_plus")
        st = pm.refresh(force=True)
        self.assertEqual(st["plan"], "go_plus")
        self.assertEqual(st["source"], "manual")
        self.assertEqual(st["key_status"], "no_subscription")

    def test_network_error_keeps_previous_paid_state(self):
        self.write_key()
        pm = self.manager("/usage-ok")
        st = pm.refresh(force=True)
        self.assertEqual(st["plan"], "go")
        pm._usage_url = self.url("/usage-500")
        st = pm.refresh(force=True)
        self.assertEqual(st["plan"], "go")
        self.assertEqual(st["source"], "api")
        self.assertTrue(st["usage"]["available"])
        self.assertIn("upstream failed", st["usage_error"])
        self.assertFalse(st["auto_hop"])

    def test_record_limit_and_expiry(self):
        pm = self.manager("/usage-ok")
        pm.refresh(force=True)
        now = time.time()
        ev = pm.record_limit("free_limit", "Free usage limit reached sk-abcdef123456")
        self.assertTrue(ev["active"])
        self.assertEqual(ev["kind"], "free_limit")
        self.assertGreater(ev["resets_at"], now)
        self.assertNotIn("sk-abcdef123456", ev["message"])
        st = pm.state()
        self.assertTrue(st["limit_active"])
        self.assertEqual(st["limit"]["count"], 1)
        with pm._lock:
            pm._limit["resets_at"] = int(now - 10)
        st = pm.state()
        self.assertFalse(st["limit_active"])

    # ---- engine behavior ------------------------------------------------
    def _engine(self) -> engine_mod.Engine:
        cfg = config.load()
        cfg["plan"] = {"override": "auto", "usage_url": self.url("/usage-403"), "refresh_seconds": 60}
        cfg["watcher"]["debounce"] = 12.0
        return engine_mod.Engine(cfg)

    def test_engine_limit_does_not_hop_restart_or_compact(self):
        self.write_key()
        eng = self._engine()
        eng.plan.refresh(force=True)
        self.assertEqual(eng.plan.plan, "free")

        def forbidden(*args, **kwargs):
            raise AssertionError("automatic hop/restart/compact must not run on limits")

        eng.warp.hop = forbidden
        eng.dismiss_banner = forbidden
        eng.compress = forbidden

        eng._on_match(
            'timestamp=2026-12-22T10:00:00.000Z level=ERROR message="Failed to drain Session" '
            'cause="AI.Error: Free usage limit reached. Free models work in OpenCode - subscribe to OpenCode Go for more."'
        )
        snap = eng.snapshot()
        self.assertEqual(snap["hops"], 0)
        self.assertEqual(snap["level"], "warn")
        self.assertEqual(snap["status"], "free limit reached")
        self.assertTrue(snap["plan"]["limit_active"])
        self.assertEqual(snap["plan"]["limit"]["kind"], "free_limit")
        self.assertEqual(snap["plan"]["limit"]["count"], 1)
        self.assertTrue(any("kein automatischer WARP-Hop" in line for line in snap["lines"]))
        self.assertFalse(any("hop fehlgeschlagen" in line for line in snap["lines"]))

        # Duplicate within debounce is ignored.
        eng._on_match("AI.Error: Free usage limit reached. subscribe to OpenCode Go")
        self.assertEqual(eng.snapshot()["plan"]["limit"]["count"], 1)

        # Benign line is ignored completely.
        eng._on_match("x-ratelimit-remaining: 4")
        self.assertEqual(eng.snapshot()["plan"]["limit"]["count"], 1)

        # A different real limit is recorded and updates honest status.
        eng._on_match("AI.Error: HTTP 429 Too Many Requests")
        snap = eng.snapshot()
        self.assertEqual(snap["plan"]["limit"]["kind"], "rate_limit")
        self.assertEqual(snap["plan"]["limit"]["count"], 2)
        self.assertEqual(snap["status"], "rate limited")
        self.assertEqual(snap["hops"], 0)

    def test_manual_hop_still_works(self):
        eng = self._engine()
        eng.warp.available = lambda: True
        eng.warp.status = lambda: "connected"
        eng.warp.hop = lambda previous="": ("203.0.113.5", "new address 203.0.113.5 (warp=on)")
        eng._hop_only()
        snap = eng.snapshot()
        self.assertEqual(snap["hops"], 1)
        self.assertEqual(snap["address"], "203.0.113.5")
        self.assertEqual(snap["level"], "ok")

    def test_engine_plan_override_persists_to_temp_config(self):
        eng = self._engine()
        eng.plan.refresh = lambda force=False: eng.plan.state()
        value = eng.set_plan_override("go_teams")
        self.assertEqual(value, "go_teams")
        self.assertEqual(eng.plan.override, "go_teams")
        saved = json.loads(config.config_path().read_text(encoding="utf-8"))
        self.assertEqual(saved["plan"]["override"], "go_teams")

    # ---- webui plan-aware health, notifications, settings ----------------
    def test_webui_health_is_honest_for_limits_and_plans(self):
        dummy = types.SimpleNamespace(_limit_detail=webui.Api._limit_detail)
        snap = {
            "running": True,
            "level": "ok",
            "status": "beobachtet",
            "plan": {
                "plan": "go",
                "label": "OpenCode Go",
                "limit": {"active": False},
            },
        }
        health = webui.Api._health(dummy, snap, "connected")
        self.assertEqual(health["status"], "ok")
        self.assertIn("Automatic IP rotation on limits is off", health["sub"])
        self.assertNotIn("auto-rotates", health["sub"].lower())

        snap["plan"]["limit"] = {
            "active": True, "kind": "go_usage", "resets_at": int(time.time()) + 3600, "at": time.time(),
        }
        health = webui.Api._health(dummy, snap, "connected")
        self.assertEqual(health["status"], "warn")
        self.assertEqual(health["title"], "Go usage limit reached")
        self.assertIn("does not rotate IPs", health["sub"])
        self.assertIn("Use balance", health["sub"])

        snap["plan"]["limit"] = {"active": True, "kind": "free_limit", "resets_at": 0}
        health = webui.Api._health(dummy, snap, "connected")
        self.assertEqual(health["title"], "Free limit reached")
        self.assertIn("daily reset", health["sub"])

        snap["plan"] = {"plan": "unlimited", "label": "Unlimited / paid", "limit": {"active": False}}
        health = webui.Api._health(dummy, snap, "connected")
        self.assertEqual(health["status"], "ok")
        self.assertIn("Unlimited / paid detected", health["sub"])

    def test_webui_notification_on_new_limit_only_once(self):
        api = webui.Api.__new__(webui.Api)
        api._lock = threading.RLock()
        api._settings = {"notify_problems": True, "notify_hops": True, "notify_limits": True}
        api._notif_health = None
        api._notif_ip = ""
        api._notif_limit_at = 0.0
        api._notif_limit_kind = ""
        api._notif_limit_active = False
        toasts: list[tuple[str, str]] = []
        api._native_toast_async = lambda title, body: toasts.append((title, body))
        plan_state = {
            "plan": "free",
            "limit": {"active": True, "kind": "free_limit", "at": 100.0, "resets_at": 0},
        }
        health = {"status": "warn", "title": "Free limit reached", "sub": "wait"}
        api._detect_notifications(health, False, "", plan_state)
        self.assertEqual(len(toasts), 1)
        self.assertIn("Free limit reached", toasts[0][1])
        self.assertIn("does not rotate IPs", toasts[0][1])
        api._detect_notifications(health, False, "", plan_state)
        self.assertEqual(len(toasts), 1)
        plan_state["limit"]["at"] = 200.0
        api._detect_notifications(health, False, "", plan_state)
        self.assertEqual(len(toasts), 2)

    def test_webui_plan_settings_update_engine(self):
        self.write_key()
        eng = self._engine()
        api = webui.Api.__new__(webui.Api)
        api._engine = eng
        api._lock = threading.RLock()
        api._settings = {"plan_override": "auto", "usage_refresh_seconds": 60, "notify_limits": True}
        api._settings_path = config.config_dir() / "app_settings.json"
        res = api.set_app_setting("plan_override", "go")
        self.assertTrue(res["ok"])
        self.assertEqual(res["value"], "go")
        self.assertEqual(eng.plan.override, "go")
        res = api.set_app_setting("usage_refresh_seconds", 5)
        self.assertTrue(res["ok"])
        self.assertEqual(res["value"], 15)
        res = api.set_app_setting("notify_limits", False)
        self.assertTrue(res["ok"])
        self.assertFalse(api._settings["notify_limits"])
        time.sleep(0.2)  # let the background refresh thread finish
        api._settings["notify_limits"] = True
        plan_state = api.get_plan(False)
        self.assertTrue(plan_state["ok"])
        self.assertTrue(plan_state["notify_limits"])
        self.assertFalse(plan_state["auto_hop"])

    def test_auto_limit_actions_are_disabled(self):
        api = webui.Api.__new__(webui.Api)
        api._guard_on = False
        api._keeper_on = True
        api._prefs = {}
        api._save_prefs = lambda: None
        res = api.toggle_worker("guard", True)
        self.assertFalse(res["ok"])
        self.assertFalse(res["on"])
        self.assertFalse(api._guard_on)
        self.assertIn("off", res["message"].lower())

        eng = self._engine()
        api._engine = eng
        api._lock = threading.RLock()
        api._settings = {"new_chat_on_limit": False}
        api._settings_path = config.config_dir() / "app_settings.json"
        res = api.set_app_setting("new_chat_on_limit", True)
        self.assertFalse(res["ok"])
        self.assertFalse(res["value"])
        self.assertFalse(api._settings["new_chat_on_limit"])

        res = api.set_app_setting("hide_limit_banner", True)
        self.assertFalse(res["ok"])
        self.assertFalse(res["value"])
        self.assertFalse(api._settings["hide_limit_banner"])
        self.assertFalse(eng.banner_on)

    def test_usage_percent_100_is_treated_as_limited(self):
        usage = plan.parse_usage({
            "usage": {
                "rolling": {"status": "ok", "percent": 100, "resetsAt": "2030-01-01T05:00:00Z"},
                "weekly": {"status": "ok", "percent": 10},
            }
        })
        self.assertTrue(usage["available"])
        self.assertTrue(usage["limited"])
        self.assertEqual(usage["rolling"]["status"], "limit_reached")
        self.assertTrue(usage["rolling"]["limited"])

    def test_expired_limit_clears_warn_status(self):
        self.write_key()
        eng = self._engine()
        eng.running = True
        eng._set("free limit reached", "warn")
        eng.plan.record_limit("free_limit", "Free usage limit reached")
        self.assertTrue(eng.snapshot()["plan"]["limit_active"])
        with eng.plan._lock:
            eng.plan._limit["resets_at"] = int(time.time() - 10)
        snap = eng.snapshot()
        self.assertFalse(snap["plan"]["limit_active"])
        self.assertEqual(snap["level"], "ok")
        self.assertEqual(snap["status"], "beobachtet")

    def test_webui_report_contains_plan_without_key(self):
        self.write_key()
        eng = self._engine()
        eng.plan.refresh(force=True)
        api = webui.Api.__new__(webui.Api)
        api._engine = eng
        api._warp_state = "connected"
        api._egress_ip = "203.0.113.9"
        api._egress_mode = "warp"
        api._port_open = True
        api._total_hops = 0
        api._token_stats = lambda: {"input": 0, "output": 0, "cache_read": 0, "sessions": 0}
        api._db_counts = lambda: {"projects": 0, "sessions": 0}
        api._settings = {}
        api._keeper_on = True
        api._guard_on = True
        api._strict = False
        api._firewall = False
        api._auto_resume = True
        api._theme = "liquid-glass"
        api._clean_endpoint = ""
        api._rank_state = lambda: {}
        api._report_files = []
        text = api._build_report()
        self.assertIn("Plan: free", text)
        self.assertIn("automatic WARP hop on limits is off", text)
        self.assertNotIn("sk-test-secret-key-123456", text)


class RealSettingsUntouchedTest(unittest.TestCase):
    def test_real_app_settings_unchanged(self):
        if _REAL_SETTINGS is None or _REAL_HASH is None:
            self.skipTest("no real app_settings.json present")
        current = hashlib.sha256(_REAL_SETTINGS.read_bytes()).hexdigest()
        self.assertEqual(current, _REAL_HASH)


if __name__ == "__main__":
    unittest.main()
