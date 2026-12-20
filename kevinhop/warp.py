"""Cloudflare WARP control: status, proxy mode, disconnect/connect hop, egress read."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import time
import urllib.request
from pathlib import Path

IS_WIN = os.name == "nt"
CREATE_NO_WINDOW = 0x08000000 if IS_WIN else 0
TRACE_URL = "https://www.cloudflare.com/cdn-cgi/trace"


def find_cli(override: str = "") -> str:
    if override:
        candidate = Path(override)
        if candidate.exists():
            return str(candidate)
    if IS_WIN:
        roots = [
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        ]
        for root in roots:
            candidate = Path(root) / "Cloudflare" / "Cloudflare WARP" / "warp-cli.exe"
            if candidate.exists():
                return str(candidate)
    return shutil.which("warp-cli") or ""


def run_cli(cli: str, args: list[str], timeout: int = 60) -> tuple[int, str]:
    if not cli:
        return 127, "warp-cli not found"
    try:
        proc = subprocess.run(
            [cli, "--accept-tos", *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired:
        return 124, "warp-cli timed out"
    except OSError as exc:
        return 1, str(exc)
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def egress(proxy_port: int, timeout: float = 12.0) -> tuple[str, str]:
    """Return (ip, warp) as seen through the local WARP proxy. Empty ip on failure."""
    proxy = f"http://127.0.0.1:{proxy_port}"
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": proxy, "https": proxy})
    )
    try:
        with opener.open(TRACE_URL, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
    except Exception:
        return "", ""
    fields = {}
    for line in body.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            fields[key.strip()] = value.strip()
    return fields.get("ip", ""), fields.get("warp", "off")


def port_open(port: int, host: str = "127.0.0.1", timeout: float = 1.5) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        return sock.connect_ex((host, port)) == 0


class Warp:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.cli = find_cli(cfg.get("cli", ""))
        self.proxy_port = int(cfg.get("proxy_port", 40000))
        self.connect_timeout = int(cfg.get("connect_timeout", 45))
        self.proxy_mode = False

    def available(self) -> bool:
        return bool(self.cli)

    def status(self) -> str:
        code, out = run_cli(self.cli, ["status"], timeout=20)
        if code != 0:
            return "missing" if code == 127 else "error"
        low = out.lower()
        if "connected" in low and "disconnected" not in low:
            return "connected"
        if "connecting" in low:
            return "connecting"
        if "disconnected" in low:
            return "disconnected"
        return "unknown"

    def set_proxy_mode(self) -> bool:
        if not self.available() or not self.cfg.get("prefer_proxy_mode", True):
            return False
        code, _ = run_cli(self.cli, ["mode", "proxy"], timeout=25)
        if code != 0:
            return False
        code, _ = run_cli(self.cli, ["proxy", "port", str(self.proxy_port)], timeout=25)
        self.proxy_mode = code == 0
        return self.proxy_mode

    def connect(self) -> tuple[bool, str]:
        code, out = run_cli(self.cli, ["connect"], timeout=60)
        return code == 0, out.strip()

    def disconnect(self) -> tuple[bool, str]:
        code, out = run_cli(self.cli, ["disconnect"], timeout=60)
        return code == 0, out.strip()

    def wait_connected(self) -> bool:
        deadline = time.monotonic() + self.connect_timeout
        while time.monotonic() < deadline:
            if self.status() == "connected":
                return True
            time.sleep(1.5)
        return False

    def hop(self, previous_ip: str = "") -> tuple[str, str]:
        """Drop the tunnel, bring it back, return the new egress ip.

        Returns (ip, message). ip is empty when the hop failed.
        """
        if not self.available():
            return "", "warp-cli not found"
        if self.cfg.get("prefer_proxy_mode", True) and not self.proxy_mode:
            self.set_proxy_mode()

        attempts = int(self.cfg.get("verify_attempts", 3))
        delay = float(self.cfg.get("verify_delay", 3.0))
        last = ""
        for attempt in range(1, attempts + 1):
            self.disconnect()
            time.sleep(1.5)
            ok, out = self.connect()
            if not ok:
                last = out or "connect failed"
                time.sleep(delay)
                continue
            if not self.wait_connected():
                last = "tunnel did not reach connected"
                time.sleep(delay)
                continue
            time.sleep(2.0)
            ip, warp_flag = egress(self.proxy_port) if self.proxy_mode else ("", "")
            if ip and ip != previous_ip:
                return ip, f"new address {ip} (warp={warp_flag or 'on'})"
            last = f"address unchanged ({ip or 'unreadable'})"
            time.sleep(delay)
        return "", last or "hop failed"
