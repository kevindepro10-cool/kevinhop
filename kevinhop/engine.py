"""Engine: log watch, hop, banner removal, compression, continue."""

from __future__ import annotations

import collections
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

from . import config, doctor, logwatch, plan, sender, theme, tokens, warp

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
CREATE_NEW_CONSOLE = 0x00000010 if os.name == "nt" else 0


def desktop_candidates(cfg: dict) -> list[str]:
    """Places the OpenCode desktop app can live, configured path first."""
    out: list[str] = []
    configured = str(cfg.get("compress", {}).get("desktop_exe", "OpenCode.exe") or "").strip()
    if configured:
        if os.path.isabs(configured) or "/" in configured or "\\" in configured:
            out.append(configured)
        else:
            found = shutil.which(configured)
            if found:
                out.append(found)
            out.append(configured)
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        out.append(str(Path(local) / "Programs" / "ai.opencode.desktop" / "opencode-desktop.exe"))
        out.append(str(Path(local) / "Programs" / "opencode" / "opencode-desktop.exe"))
        out.append(str(Path(local) / "Programs" / "opencode" / "OpenCode.exe"))
    out.extend(["opencode-desktop.exe", "OpenCode.exe"])
    seen: set[str] = set()
    unique: list[str] = []
    for cand in out:
        key = cand.lower()
        if cand and key not in seen:
            seen.add(key)
            unique.append(cand)
    return unique


def resolve_desktop_exe(cfg: dict) -> str:
    for cand in desktop_candidates(cfg):
        path = Path(cand)
        if path.is_file():
            return str(path)
        found = shutil.which(cand)
        if found and Path(found).is_file():
            return found
    return ""


def cli_candidates(cfg: dict) -> list[str]:
    """Real OpenCode CLI locations; the openhop shim is deliberately skipped."""
    out: list[str] = []
    configured = str(cfg.get("opencode", {}).get("command", "opencode") or "").strip()
    if configured and (os.path.isabs(configured) or "/" in configured or "\\" in configured):
        out.append(configured)
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        out.append(str(Path(local) / "Programs" / "ai.opencode.desktop" / "opencode-cli.exe"))
    roaming = os.environ.get("APPDATA", "")
    if roaming:
        out.append(str(Path(roaming) / "npm" / "node_modules" / "@opencode" / "cli" / "bin" / "opencode.exe"))
    for name in (configured or "opencode", "opencode.exe", "opencode"):
        found = shutil.which(name)
        if found:
            out.append(found)
    seen: set[str] = set()
    unique: list[str] = []
    for cand in out:
        low = str(cand).replace("/", "\\").lower()
        if not cand or low in seen:
            continue
        if "\\appdata\\local\\openhop\\bin\\" in low:
            continue
        seen.add(low)
        unique.append(str(cand))
    return unique


def resolve_cli_exe(cfg: dict) -> str:
    for cand in cli_candidates(cfg):
        path = Path(cand)
        if path.is_file():
            return str(path)
    return ""


def opencode_env(cfg: dict, warp_obj) -> dict:
    env = dict(os.environ)
    if cfg.get("opencode", {}).get("launch_env_proxy", True) and getattr(warp_obj, "proxy_mode", False):
        proxy = f"http://127.0.0.1:{warp_obj.proxy_port}"
        for key in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy", "http_proxy", "all_proxy"):
            env[key] = proxy
    return env


_LIMIT_STATUSES = (
    "free limit reached",
    "go usage limit reached",
    "rate limited",
    "quota reached",
    "limit reached",
)


def _limit_status(kind: str) -> tuple[str, str]:
    if kind == "free_limit":
        return "free limit reached", "warn"
    if kind == "go_usage":
        return "go usage limit reached", "warn"
    if kind == "rate_limit":
        return "rate limited", "warn"
    if kind == "quota":
        return "quota reached", "warn"
    return "limit reached", "warn"


class Engine:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.lock = threading.RLock()
        self.theme = theme.load()
        self.warp = warp.Warp(cfg["warp"])
        self.tokens = tokens.TokenTracker(
            cfg["tokens"].get("context_limit", 200_000),
            cfg["tokens"].get("compact_at", 170_000),
        )
        self.plan = plan.PlanManager(cfg)
        self.tailer = logwatch.Tailer(
            on_match=self._on_match,
            on_line=self._on_line,
            patterns=cfg["watcher"]["patterns"],
            dirs=cfg["opencode"]["log_dirs"],
            poll=cfg["watcher"]["poll_interval"],
        )
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._hop_guard = threading.Lock()
        self._last_hop = 0.0
        self._last_limit_kind = ""
        self._last_limit_at = 0.0
        self.running = False
        self.status = "bereit"
        self.level = "idle"
        self.address = "-"
        self.warp_state = "unknown"
        self.hops = 0
        self.banner_on = False  # automatic banner removal/restart on limits is off
        self.lines: collections.deque[str] = collections.deque(maxlen=400)

    # ---- reporting -----------------------------------------------------
    def note(self, message: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        with self.lock:
            self.lines.append(f"{stamp}  {message}")
        print(f"[kevin hop] {message}", flush=True)

    def _on_line(self, line: str) -> None:
        self.tokens.observe(line)

    def snapshot(self) -> dict:
        plan_state = self.plan.state()
        with self.lock:
            if (
                not plan_state.get("limit_active")
                and self.level == "warn"
                and self.status in _LIMIT_STATUSES
            ):
                self.status = "beobachtet" if self.running else "bereit"
                self.level = "ok" if self.running else "idle"
            return {
                "status": self.status,
                "level": self.level,
                "address": self.address,
                "warp": self.warp_state,
                "hops": self.hops,
                "banner": self.banner_on,
                "running": self.running,
                "tokens": self.tokens.state(),
                "plan": plan_state,
                "lines": list(self.lines),
                "log": self._log_name(),
                "c1": self.theme.c1,
                "c2": self.theme.c2,
            }

    def _log_name(self) -> str:
        path = self.tailer.current()
        return os.path.basename(str(path)) if path else ""

    def _set(self, status: str, level: str) -> None:
        with self.lock:
            self.status = status
            self.level = level

    # ---- lifecycle -----------------------------------------------------
    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self.running = True
        self._thread = threading.Thread(target=self._loop, name="hop-watch", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self.tailer.stop()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        self.running = False
        self._set("gestoppt", "idle")
        self.note("watcher gestoppt")

    def shutdown(self) -> None:
        """Signal every worker and return at once, for window close."""
        self._stop.set()
        self.running = False
        try:
            self.tailer.stop()
        except Exception:
            pass

    def toggle(self) -> bool:
        if self.running:
            self.stop()
        else:
            self.tailer = logwatch.Tailer(
                on_match=self._on_match,
                on_line=self._on_line,
                patterns=self.cfg["watcher"]["patterns"],
                dirs=self.cfg["opencode"]["log_dirs"],
                poll=self.cfg["watcher"]["poll_interval"],
            )
            self.start()
        return self.running

    def _loop(self) -> None:
        threading.Thread(target=self.plan.refresh, name="plan-refresh", daemon=True).start()
        self.warp_state = self.warp.status() if self.warp.available() else "missing"
        self.note(f"warp {self.warp_state}")
        if self.warp.available() and warp.port_open(self.warp.proxy_port):
            ip, flag = warp.egress(self.warp.proxy_port)
            if ip:
                with self.lock:
                    self.address = ip
                self.note(f"aktuelle ausgangs-ip {ip} (warp={flag or 'unbekannt'})")
        if self.warp_state != "connected":
            self._set("tunnel unten", "busy")
        else:
            self._set("beobachtet", "ok")
        self.tailer.run()
        self._set("gestoppt", "idle")

    # ---- limit handling (honest: observe, explain, notify; no auto hop) --
    def _on_match(self, line: str) -> None:
        kind = plan.classify_limit_line(line)
        if not kind:
            return
        debounce = float(self.cfg.get("watcher", {}).get("debounce", 12.0) or 12.0)
        now = time.monotonic()
        with self.lock:
            if kind == self._last_limit_kind and now - self._last_limit_at < debounce:
                return
            self._last_limit_kind = kind
            self._last_limit_at = now
        clean = plan.sanitize_message(line)[:200]
        self.plan.record_limit(kind, clean)
        status, level = _limit_status(kind)
        self._set(status, level)
        self.note(f"limit erkannt ({kind}): {clean} - kein automatischer WARP-Hop")

    def hop_in_progress(self) -> bool:
        return self._hop_guard.locked()

    def set_plan_override(self, value: str) -> str:
        normalized = self.plan.set_override(value)
        block = self.cfg.get("plan")
        if not isinstance(block, dict):
            block = {}
            self.cfg["plan"] = block
        block["override"] = normalized
        try:
            config.save(self.cfg)
        except OSError as exc:
            self.note(f"plan-einstellung nicht gespeichert: {exc}")
        threading.Thread(
            target=self.plan.refresh, kwargs={"force": True}, name="plan-refresh", daemon=True
        ).start()
        self.note(f"plan override: {normalized}")
        return normalized

    def dismiss_banner(self) -> None:
        if not self.cfg["compress"].get("restart_desktop", True):
            self.note("banner-removal aus")
            return
        self._set("banner wird entfernt", "busy")
        if os.name == "nt":
            exe = str(self.cfg["compress"].get("desktop_exe", "OpenCode.exe") or "OpenCode.exe")
            names: list[str] = []
            for cand in (exe, "opencode-desktop.exe", "OpenCode.exe"):
                stem = Path(cand).stem
                if stem and stem.lower() not in (n.lower() for n in names):
                    names.append(stem)
            killed = False
            for name in names:
                proc = subprocess.run(["taskkill", "/IM", name + ".exe", "/F"], capture_output=True,
                                      creationflags=CREATE_NO_WINDOW)
                if proc.returncode == 0:
                    killed = True
                    break
            if not killed:
                self.note("kein laufendes opencode-desktop gefunden")
            time.sleep(2.0)
            path = resolve_desktop_exe(self.cfg)
            env = opencode_env(self.cfg, self.warp)
            try:
                if path:
                    subprocess.Popen([path], env=env)
                    self.note(f"{Path(path).name} neu gestartet, banner weg")
                else:
                    subprocess.Popen(["cmd", "/c", "start", "", exe], env=env,
                                     creationflags=CREATE_NO_WINDOW)
                    self.note(f"{exe} neu gestartet, banner weg")
            except OSError as exc:
                self.note(f"neustart fehlgeschlagen: {exc}")
        else:
            subprocess.run(["pkill", "-f", "opencode"], capture_output=True)
            time.sleep(2.0)
            path = shutil.which(self.cfg["opencode"].get("command", "opencode"))
            if path:
                subprocess.Popen([path])
                self.note("opencode neu gestartet")
            else:
                self.note("opencode binary nicht gefunden")

    def compress(self, send_continue: bool = False) -> None:
        block = self.cfg["compress"]
        command = block.get("command", "/compact")
        title = self.cfg["opencode"].get("window_title", "OpenCode")

        self._set("chat wird komprimiert", "busy")
        ok, message = sender.send_continue({"method": self.cfg["sender"]["method"],
                                            "text": command,
                                            "api_url": self.cfg["sender"].get("api_url", ""),
                                            "api_payload": self.cfg["sender"].get("api_payload", {}),
                                            "api_timeout": self.cfg["sender"].get("api_timeout", 15)},
                                           title)
        self.note(("komprimierung gesendet: " if ok else "komprimierung fehlgeschlagen: ") + message)
        if not ok:
            self._set("komprimierung fehlgeschlagen", "bad")
            return

        if send_continue and block.get("auto_continue", True):
            time.sleep(float(block.get("post_delay", 6.0)))
            text = block.get("continue_text", "weiter")
            ok2, message2 = sender.send_continue({"method": self.cfg["sender"]["method"],
                                                  "text": text,
                                                  "api_url": self.cfg["sender"].get("api_url", ""),
                                                  "api_payload": self.cfg["sender"].get("api_payload", {}),
                                                  "api_timeout": self.cfg["sender"].get("api_timeout", 15)},
                                                 title)
            self.note(("weiter gesendet: " if ok2 else "weiter fehlgeschlagen: ") + message2)
        self._set("beobachtet", "ok")

    def compress_now(self) -> None:
        threading.Thread(target=self.compress, kwargs={"send_continue": True},
                         name="compress", daemon=True).start()

    def hop_now(self) -> None:
        threading.Thread(target=self._hop_only, name="hop", daemon=True).start()

    def _hop_only(self) -> None:
        if not self._hop_guard.acquire(blocking=False):
            self.note("hop läuft bereits")
            return
        try:
            self._set("neue ip wird geholt", "busy")
            ip, message = self.warp.hop(self.address if self.address != "-" else "")
            self.warp_state = self.warp.status() if self.warp.available() else "missing"
            if ip:
                with self.lock:
                    self.address = ip
                    self.hops += 1
                self.note(message)
                self._set("beobachtet", "ok")
            else:
                self.note(f"hop fehlgeschlagen: {message}")
                self._set("hop fehlgeschlagen", "bad")
        finally:
            self._hop_guard.release()

    def fix_everything(self) -> None:
        def work() -> None:
            self._set("prüft alle teile", "busy")
            for action in doctor.repair(self.cfg):
                self.note(action)
            rows = doctor.check_all(self.cfg)
            bad = [r for r in rows if not r["ok"]]
            for row in rows:
                self.note(f"{'ok  ' if row['ok'] else 'bad '} {row['name']}: {row['detail']}")
            self.warp_state = self.warp.status() if self.warp.available() else "missing"
            self._set("alles läuft" if not bad else f"{len(bad)} teil(e) prüfen",
                      "ok" if not bad else "bad")

        threading.Thread(target=work, name="fix", daemon=True).start()

    def launch_opencode(self) -> tuple[bool, str]:
        env = opencode_env(self.cfg, self.warp)
        command = str(self.cfg["opencode"].get("command", "opencode") or "opencode")
        exe = resolve_cli_exe(self.cfg)
        if not exe:
            self.note(f"start fehlgeschlagen: {command} nicht gefunden")
            return False, "OpenCode CLI was not found on this PC."
        try:
            if os.name == "nt" and exe.lower().endswith((".cmd", ".bat")):
                subprocess.Popen(["cmd", "/c", "start", "", exe], env=env,
                                 creationflags=CREATE_NO_WINDOW)
            elif os.name == "nt":
                subprocess.Popen([exe], env=env, creationflags=CREATE_NEW_CONSOLE)
            else:
                subprocess.Popen([exe], env=env)
            self.note(f"{Path(exe).name} gestartet")
            return True, f"{Path(exe).name} started"
        except OSError as exc:
            self.note(f"start fehlgeschlagen: {exc}")
            return False, str(exc)

    # ---- settings ------------------------------------------------------
    def set_theme(self, c1: str, c2: str) -> None:
        self.theme = theme.Theme(c1, c2)
        theme.save(self.theme)

    def set_banner(self, value: bool) -> None:
        self.banner_on = bool(value)
        self.cfg["compress"]["restart_desktop"] = bool(value)
        config.save(self.cfg)
        self.note(f"banner-removal {'an' if value else 'aus'}")


def _print_rows(rows: list[dict]) -> int:
    bad = 0
    for row in rows:
        mark = "ok " if row["ok"] else "bad"
        if not row["ok"]:
            bad += 1
        print(f"[{mark}] {row['name']:<14} {row['detail']}")
    return 1 if bad else 0


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="kevin-hop",
                                     description="holt eine neue IP, komprimiert den Chat, tippt weiter")
    parser.add_argument("--hop", action="store_true")
    parser.add_argument("--doctor", action="store_true")
    parser.add_argument("--fix", action="store_true")
    parser.add_argument("--headless", action="store_true")
    args = parser.parse_args(argv)

    cfg = config.load()

    if args.doctor:
        return _print_rows(doctor.check_all(cfg))
    if args.fix:
        for action in doctor.repair(cfg):
            print(f"[fix] {action}")
        return _print_rows(doctor.check_all(cfg))

    engine = Engine(cfg)

    if args.hop:
        ip, message = engine.warp.hop("")
        print(message)
        return 0 if ip else 1

    if args.headless:
        engine.start()
        try:
            while True:
                time.sleep(1.0)
        except KeyboardInterrupt:
            engine.stop()
        return 0

    if os.name == "nt":
        try:
            from . import webui

            return webui.run(engine)
        except Exception:
            import traceback

            try:
                config.config_dir().mkdir(parents=True, exist_ok=True)
                (config.config_dir() / "webui-error.log").write_text(
                    traceback.format_exc(), encoding="utf-8"
                )
            except OSError:
                pass
            traceback.print_exc()

    from . import ui

    ui.run(engine)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
