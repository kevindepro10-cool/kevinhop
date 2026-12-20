"""Send "continue" into the OpenCode window: SendInput, xdotool, or an HTTP hook."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import urllib.request

IS_WIN = os.name == "nt"

if IS_WIN:
    import ctypes
    from ctypes import wintypes

    ULONG_PTR = wintypes.WPARAM
    INPUT_KEYBOARD = 1
    KEYEVENTF_KEYUP = 0x0002
    KEYEVENTF_UNICODE = 0x0004
    VK_RETURN = 0x0D

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", wintypes.DWORD),
            ("wParamL", wintypes.WORD),
            ("wParamH", wintypes.WORD),
        ]

    class _UNION(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _UNION)]

    def _find_window(title: str) -> int:
        user32 = ctypes.windll.user32
        needle = title.lower()
        hits: list[int] = []
        proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def callback(hwnd, _lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            if needle in buf.value.lower():
                hits.append(hwnd)
                return False
            return True

        user32.EnumWindows(proc_type(callback), 0)
        return hits[0] if hits else 0

    def _key_event(scan: int, flags: int, vk: int = 0) -> "INPUT":
        event = INPUT()
        event.type = INPUT_KEYBOARD
        event.u.ki.wVk = vk
        event.u.ki.wScan = scan
        event.u.ki.dwFlags = flags
        event.u.ki.time = 0
        event.u.ki.dwExtraInfo = 0
        return event

    def _send_inputs(events: list) -> None:
        if not events:
            return
        arr = (INPUT * len(events))(*events)
        ctypes.windll.user32.SendInput(len(events), arr, ctypes.sizeof(INPUT))

    def _win_send(text: str, title: str) -> tuple[bool, str]:
        user32 = ctypes.windll.user32
        hwnd = _find_window(title)
        if not hwnd:
            return False, f"no window matching {title!r}"
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.35)
        events = []
        for ch in text:
            events.append(_key_event(ord(ch), KEYEVENTF_UNICODE))
            events.append(_key_event(ord(ch), KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
        events.append(_key_event(0, 0, VK_RETURN))
        events.append(_key_event(0, KEYEVENTF_KEYUP, VK_RETURN))
        _send_inputs(events)
        return True, f"typed into window 0x{hwnd:x}"


def _x11_send(text: str, title: str) -> tuple[bool, str]:
    if not shutil.which("xdotool"):
        return False, "xdotool not installed"
    try:
        found = subprocess.run(
            ["xdotool", "search", "--name", title],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    ids = found.stdout.split()
    if not ids:
        return False, f"no window matching {title!r}"
    wid = ids[-1]
    subprocess.run(["xdotool", "windowactivate", "--sync", wid], timeout=10, check=False)
    time.sleep(0.35)
    subprocess.run(["xdotool", "type", "--delay", "12", "--", text], timeout=20, check=False)
    subprocess.run(["xdotool", "key", "Return"], timeout=10, check=False)
    return True, f"typed into window {wid}"


def _http_send(url: str, payload: dict, timeout: float) -> tuple[bool, str]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return True, f"hook returned {resp.status}"
    except Exception as exc:
        return False, str(exc)


def send_continue(cfg: dict, window_title: str = "OpenCode") -> tuple[bool, str]:
    method = (cfg.get("method") or "keys").lower()
    text = cfg.get("text") or "continue"
    title = window_title or "OpenCode"

    if method == "http":
        url = cfg.get("api_url") or ""
        if not url:
            return False, "sender.api_url is empty"
        return _http_send(url, cfg.get("api_payload") or {}, float(cfg.get("api_timeout", 15)))

    if method != "keys":
        return False, f"unknown sender.method {method!r}"

    if IS_WIN:
        return _win_send(text, title)
    return _x11_send(text, title)
