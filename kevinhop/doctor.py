"""Preflight checks. One row per part, each with a verdict and a reason."""

from __future__ import annotations

import os
import shutil

from . import logwatch, warp


def _row(name: str, ok: bool, detail: str) -> dict:
    return {"name": name, "ok": ok, "detail": detail}


def check_all(cfg: dict) -> list[dict]:
    rows: list[dict] = []

    opencode_cmd = cfg["opencode"].get("command", "opencode")
    opencode_path = shutil.which(opencode_cmd)
    rows.append(
        _row(
            "OpenCode",
            bool(opencode_path),
            opencode_path or f"{opencode_cmd!r} not on PATH (desktop app only is fine)",
        )
    )

    client = warp.Warp(cfg["warp"])
    rows.append(
        _row("WARP CLI", client.available(), client.cli or "warp-cli not found")
    )

    state = client.status() if client.available() else "missing"
    rows.append(_row("Tunnel", state == "connected", state))

    port = int(cfg["warp"].get("proxy_port", 40000))
    listening = warp.port_open(port)
    rows.append(
        _row(
            "Proxy port",
            listening,
            f"127.0.0.1:{port} " + ("listening" if listening else "closed"),
        )
    )

    log_file = logwatch.newest_log(cfg["opencode"].get("log_dirs", []))
    rows.append(
        _row(
            "OpenCode log",
            log_file is not None,
            str(log_file) if log_file else "no *.log under the configured dirs",
        )
    )

    if listening:
        ip, flag = warp.egress(port)
        rows.append(
            _row(
                "Egress",
                bool(ip),
                f"{ip or 'unreadable'} warp={flag or 'unknown'}",
            )
        )
    else:
        rows.append(_row("Egress", False, "skipped, proxy port closed"))

    sender = cfg["sender"].get("method", "keys")
    if sender == "keys":
        if os.name == "nt":
            rows.append(_row("Sender", True, "SendInput (windows)"))
        else:
            has_xdo = shutil.which("xdotool") is not None
            rows.append(_row("Sender", has_xdo, "xdotool" if has_xdo else "xdotool missing"))
    else:
        rows.append(_row("Sender", bool(cfg["sender"].get("api_url")), sender))

    return rows


def repair(cfg: dict) -> list[str]:
    """Bring the parts up in order. Returns human-readable actions taken."""
    actions: list[str] = []
    client = warp.Warp(cfg["warp"])

    if not client.available():
        actions.append("WARP CLI missing, install Cloudflare WARP first")
        return actions

    if client.set_proxy_mode():
        actions.append(f"proxy mode on, port {client.proxy_port}")
    else:
        actions.append("proxy mode refused, falling back to whole-PC tunnel")

    state = client.status()
    if state != "connected":
        ok, out = client.connect()
        actions.append(f"connect -> {'ok' if ok else out or 'failed'}")
        if ok and client.wait_connected():
            actions.append("tunnel up")
        else:
            actions.append("tunnel not confirmed")

    if client.proxy_mode:
        ip, flag = warp.egress(client.proxy_port)
        actions.append(f"egress {ip or 'unreadable'} warp={flag or 'unknown'}")

    log_file = logwatch.newest_log(cfg["opencode"].get("log_dirs", []))
    actions.append(f"log {log_file}" if log_file else "log not found, open OpenCode once")

    return actions
