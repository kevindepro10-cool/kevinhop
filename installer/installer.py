"""kevin hop installer / updater / uninstaller.

Build with build_installer.ps1 -> dist/kevin-hop-setup-<version>.exe.
The installer embeds only dist/kevin-hop.exe as payload and never uploads or
collects personal files.
"""

from __future__ import annotations

import argparse
import base64
import ctypes
import json
import math
import os
import queue
import shutil
import subprocess
import sys
import struct
import threading
import time
import zlib
import winreg
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from kevinhop import __version__ as APP_VERSION  # noqa: E402

APP_NAME = "kevin hop"
EXE_NAME = "kevin-hop.exe"
UNINSTALLER_NAME = "uninstall.exe"
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\kevin-hop"
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
CREATE_NEW_PROCESS_GROUP = 0x00000200


def _resource_dir() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def _is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _default_install_dir() -> Path:
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local) / "Programs" / "kevin-hop"


def _find_payload(override: str = "") -> Path:
    candidates: list[Path] = []
    if override:
        candidates.append(Path(override))
    candidates.extend(
        [
            _resource_dir() / "payload" / EXE_NAME,
            ROOT / "dist" / EXE_NAME,
        ]
    )
    for path in candidates:
        if path.is_file():
            return path
    raise FileNotFoundError("kevin-hop.exe payload not found in installer")


# ---------------------------------------------------------------------------
# Registry / shortcuts
# ---------------------------------------------------------------------------
def _read_install_dir() -> Path | None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY, 0, winreg.KEY_READ) as key:
            value, _ = winreg.QueryValueEx(key, "InstallLocation")
        raw = str(value or "").strip().strip('"')
        if raw:
            return Path(raw)
    except OSError:
        pass
    return None


def _write_registry(install_dir: Path) -> bool:
    try:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY, 0, winreg.KEY_SET_VALUE) as key:
            exe = install_dir / EXE_NAME
            uninstaller = install_dir / UNINSTALLER_NAME
            size_kb = 0
            try:
                size_kb = max(1, int(exe.stat().st_size / 1024))
            except OSError:
                pass
            values = {
                "DisplayName": APP_NAME,
                "DisplayVersion": APP_VERSION,
                "Publisher": APP_NAME,
                "InstallLocation": str(install_dir),
                "DisplayIcon": f"{exe},0",
                "UninstallString": f'"{uninstaller}" --uninstall',
                "QuietUninstallString": f'"{uninstaller}" --uninstall --silent',
                "InstallDate": time.strftime("%Y%m%d"),
                "EstimatedSize": size_kb,
                "NoModify": 1,
                "NoRepair": 1,
            }
            for name, value in values.items():
                kind = winreg.REG_DWORD if isinstance(value, int) else winreg.REG_SZ
                winreg.SetValueEx(key, name, 0, kind, value)
        return True
    except OSError:
        return False


def _delete_registry() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY, 0, winreg.KEY_ALL_ACCESS) as key:
            names: list[str] = []
            idx = 0
            while True:
                try:
                    names.append(winreg.EnumValue(key, idx)[0])
                    idx += 1
                except OSError:
                    break
            for name in names:
                try:
                    winreg.DeleteValue(key, name)
                except OSError:
                    pass
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY)
        return True
    except OSError:
        return False


def _desktop_dir() -> Path:
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            0,
            winreg.KEY_READ,
        ) as key:
            value, _ = winreg.QueryValueEx(key, "Desktop")
        expanded = Path(os.path.expandvars(str(value)))
        if str(expanded):
            return expanded
    except OSError:
        pass
    return Path.home() / "Desktop"


def _start_menu_dir() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def _shortcut_paths() -> list[Path]:
    return [
        _desktop_dir() / f"{APP_NAME}.lnk",
        _start_menu_dir() / f"{APP_NAME}.lnk",
    ]


def _ps_quote(value: str) -> str:
    return str(value or "").replace("'", "''")


def _create_shortcut(lnk: Path, target: Path, workdir: Path) -> bool:
    try:
        lnk.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    ps = (
        "$ErrorActionPreference = 'Stop'; try { "
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$s = $ws.CreateShortcut('{_ps_quote(str(lnk))}'); "
        f"$s.TargetPath = '{_ps_quote(str(target))}'; "
        f"$s.WorkingDirectory = '{_ps_quote(str(workdir))}'; "
        f"$s.IconLocation = '{_ps_quote(str(target))},0'; "
        f"$s.Description = '{_ps_quote(APP_NAME)}'; "
        "$s.Save(); } catch { exit 1 }"
    )
    try:
        encoded = base64.b64encode(ps.encode("utf-16-le")).decode("ascii")
        proc = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-EncodedCommand",
                encoded,
            ],
            capture_output=True,
            timeout=25,
            creationflags=CREATE_NO_WINDOW,
        )
        return proc.returncode == 0 and lnk.is_file()
    except Exception:
        return False


def _create_shortcuts(install_dir: Path) -> list[str]:
    created: list[str] = []
    target = install_dir / EXE_NAME
    for lnk in _shortcut_paths():
        if _create_shortcut(lnk, target, install_dir):
            created.append(str(lnk))
    return created


def _remove_shortcuts() -> None:
    for lnk in _shortcut_paths():
        try:
            if lnk.is_file():
                lnk.unlink()
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Install / update / uninstall
# ---------------------------------------------------------------------------
def _copy_file_retry(src: Path, dest: Path, timeout: float = 25.0) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if src.resolve() == dest.resolve():
        return
    tmp = dest.with_name(dest.name + ".new")
    deadline = time.time() + timeout
    last_exc: Exception | None = None
    while True:
        try:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
            shutil.copy2(src, tmp)
            os.replace(tmp, dest)
            return
        except (PermissionError, OSError) as exc:
            last_exc = exc
            if time.time() >= deadline:
                break
            time.sleep(0.4)
    try:
        if tmp.exists():
            tmp.unlink()
    except OSError:
        pass
    raise RuntimeError(f"Datei ist gesperrt: {dest.name} ({last_exc})")


def install(
    payload: Path,
    install_dir: Path,
    shortcuts: bool = True,
    registry: bool = True,
    progress=None,
) -> dict:
    result: dict = {
        "ok": False,
        "version": APP_VERSION,
        "dir": str(install_dir),
        "shortcuts": [],
        "registry": False,
        "error": "",
    }
    try:
        install_dir.mkdir(parents=True, exist_ok=True)
        if progress:
            progress(10, "Kopiere kevin-hop.exe …")
        _copy_file_retry(payload, install_dir / EXE_NAME, timeout=25.0)
        if progress:
            progress(55, "Kopiere Deinstallationsprogramm …")
        if _is_frozen():
            self_exe = Path(sys.executable)
            uninstaller = install_dir / UNINSTALLER_NAME
            if self_exe.resolve() != uninstaller.resolve():
                _copy_file_retry(self_exe, uninstaller, timeout=25.0)
        if shortcuts:
            if progress:
                progress(75, "Erstelle Verknüpfungen …")
            result["shortcuts"] = _create_shortcuts(install_dir)
        if registry:
            if progress:
                progress(88, "Registriere kevin hop …")
            result["registry"] = _write_registry(install_dir)
        if progress:
            progress(100, "Installation abgeschlossen.")
        result["ok"] = True
    except Exception as exc:
        result["error"] = str(exc)
    return result


def _launch_app(install_dir: Path) -> bool:
    exe = install_dir / EXE_NAME
    if not exe.is_file():
        return False
    try:
        subprocess.Popen(
            [str(exe)],
            cwd=str(install_dir),
            close_fds=True,
            creationflags=CREATE_NEW_PROCESS_GROUP,
        )
        return True
    except Exception:
        return False


def uninstall(install_dir: Path, shortcuts: bool = True, registry: bool = True) -> dict:
    result: dict = {
        "ok": False,
        "dir": str(install_dir),
        "shortcuts_removed": False,
        "registry_removed": False,
        "error": "",
    }
    try:
        if shortcuts:
            _remove_shortcuts()
            result["shortcuts_removed"] = True
        if registry:
            result["registry_removed"] = _delete_registry()
        self_exe = Path(sys.executable).resolve() if _is_frozen() else Path()
        for name in (EXE_NAME, UNINSTALLER_NAME):
            path = install_dir / name
            if not path.exists():
                continue
            if _is_frozen() and path.resolve() == self_exe:
                continue
            for _ in range(20):
                try:
                    path.unlink()
                    break
                except PermissionError:
                    time.sleep(0.4)
                except OSError:
                    break
        if _is_frozen() and self_exe.parent.resolve() == install_dir.resolve():
            # Running uninstall.exe from inside the install dir: wait until this
            # process has exited, then remove uninstall.exe and the empty folder.
            ps = (
                "$ErrorActionPreference = 'SilentlyContinue'; "
                "Start-Sleep -Milliseconds 1200; "
                f"$p = '{_ps_quote(str(self_exe))}'; $d = '{_ps_quote(str(install_dir))}'; "
                "for ($i = 0; $i -lt 25; $i++) { "
                "  if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Force -ErrorAction SilentlyContinue } "
                "  if (-not (Test-Path -LiteralPath $p)) { break } "
                "  Start-Sleep -Milliseconds 300 "
                "}; "
                "if ((Test-Path -LiteralPath $d) -and -not (Get-ChildItem -LiteralPath $d -Force -ErrorAction SilentlyContinue | Select-Object -First 1)) { "
                "  Remove-Item -LiteralPath $d -Force -ErrorAction SilentlyContinue "
                "}"
            )
            try:
                encoded = base64.b64encode(ps.encode("utf-16-le")).decode("ascii")
                subprocess.Popen(
                    [
                        "powershell.exe",
                        "-NoProfile",
                        "-NonInteractive",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-EncodedCommand",
                        encoded,
                    ],
                    cwd=str(install_dir.parent),
                    creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
                    close_fds=True,
                )
            except Exception:
                pass
        else:
            try:
                if install_dir.is_dir() and not any(install_dir.iterdir()):
                    install_dir.rmdir()
            except OSError:
                pass
        result["ok"] = True
    except Exception as exc:
        result["error"] = str(exc)
    return result


def _write_result(path: str, payload: dict) -> None:
    if not path:
        return
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(payload, indent=2), encoding="utf-8")
    except OSError:
        pass


# ---------------------------------------------------------------------------
# GUI (Orbit Deck / Liquid Glass look)
# ---------------------------------------------------------------------------
def _rr_points(x1: float, y1: float, x2: float, y2: float, r: float, steps: int = 8) -> list[float]:
    if x2 < x1:
        x1, x2 = x2, x1
    if y2 < y1:
        y1, y2 = y2, y1
    r = max(0.0, min(float(r), (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    pts: list[float] = []
    corners = [
        (x2 - r, y1 + r, -90.0),
        (x2 - r, y2 - r, 0.0),
        (x1 + r, y2 - r, 90.0),
        (x1 + r, y1 + r, 180.0),
    ]
    for cx, cy, start in corners:
        for i in range(steps + 1):
            ang = math.radians(start + 90.0 * i / steps)
            pts.extend([cx + r * math.cos(ang), cy + r * math.sin(ang)])
    return pts


def _encode_png(width: int, height: int, pixels: bytes) -> bytes:
    raw = bytearray()
    stride = width * 3
    for y in range(height):
        raw.append(0)
        raw.extend(pixels[y * stride:(y + 1) * stride])

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
        + chunk(b"IEND", b"")
    )


def _make_background_png(width: int, height: int, sidebar_w: int) -> bytes:
    glows = [
        (0.14 * width, 0.04 * height, 0.62 * width, 255, 255, 255, 0.17),
        (0.88 * width, 0.04 * height, 0.56 * width, 226, 234, 248, 0.12),
        (0.72 * width, 0.96 * height, 0.60 * width, 255, 255, 255, 0.09),
        (0.04 * width, 0.92 * height, 0.54 * width, 166, 180, 200, 0.11),
    ]
    px = bytearray(width * height * 3)
    idx = 0
    for y in range(height):
        ty = y / max(1, height - 1)
        br = 10.0 + (4.0 - 10.0) * ty
        bg = 13.0 + (5.0 - 13.0) * ty
        bb = 19.0 + (7.0 - 19.0) * ty
        for x in range(width):
            r, g, b = br, bg, bb
            for gx, gy, rad, gr, gg, gb, ga in glows:
                dx = (x - gx) / rad
                dy = (y - gy) / rad
                d2 = dx * dx + dy * dy
                if d2 < 1.0:
                    f = 1.0 - d2
                    a = f * f * ga
                    r += (gr - r) * a
                    g += (gg - g) * a
                    b += (gb - b) * a
            vx = (x / width - 0.5) * 2.0
            vy = (y / height - 0.5) * 2.0
            v = 1.0 - 0.16 * (vx * vx + vy * vy) * 0.5
            r *= v
            g *= v
            b *= v
            if x < sidebar_w:
                a = 0.58
                r = r * (1.0 - a) + 9.0 * a
                g = g * (1.0 - a) + 12.0 * a
                b = b * (1.0 - a) + 17.0 * a
                if y < 130:
                    sh = (1.0 - y / 130.0) * 0.05
                    r += (255.0 - r) * sh
                    g += (255.0 - g) * sh
                    b += (255.0 - b) * sh
            elif x == sidebar_w:
                r, g, b = 38.0, 44.0, 56.0
            if y == 42 and x >= sidebar_w:
                r, g, b = 28.0, 33.0, 43.0
            elif y < 42 and x >= sidebar_w:
                a = 0.16
                r = r * (1.0 - a) + 17.0 * a
                g = g * (1.0 - a) + 21.0 * a
                b = b * (1.0 - a) + 29.0 * a
            px[idx] = max(0, min(255, int(r)))
            px[idx + 1] = max(0, min(255, int(g)))
            px[idx + 2] = max(0, min(255, int(b)))
            idx += 3
    return _encode_png(width, height, px)


def _run_gui(default_dir: Path, launch_default: bool = True) -> int:
    import tkinter as tk
    import tkinter.font as tkfont
    from tkinter import filedialog, messagebox

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

    W, H = 700, 470
    SIDEBAR = 210
    BG = "#07090d"
    CARD = "#11151c"
    CARD_LINE = "#262d39"
    FIELD = "#0a0d12"
    FIELD_LINE = "#2b3341"
    TEXT = "#f4f6f9"
    MUTED = "#b6bdc9"
    DIM = "#7e8795"
    ACCENT = "#eef2f7"
    INK = "#0a0d12"

    root = tk.Tk()
    root.title(f"{APP_NAME} Setup {APP_VERSION}")
    root.configure(bg=BG)
    root.overrideredirect(True)
    root.resizable(False, False)
    root.geometry(f"{W}x{H}+{(root.winfo_screenwidth() - W) // 2}+{(root.winfo_screenheight() - H) // 2}")

    canvas = tk.Canvas(root, width=W, height=H, bg=BG, highlightthickness=0, bd=0)
    canvas.pack(fill="both", expand=True)

    bg_img = tk.PhotoImage(data=base64.b64encode(_make_background_png(W, H, SIDEBAR)))
    canvas.create_image(0, 0, anchor="nw", image=bg_img, tags=("bg",))
    root._kh_bg = bg_img  # type: ignore[attr-defined]

    def rr(x1: float, y1: float, x2: float, y2: float, r: float, **kw):
        return canvas.create_polygon(_rr_points(x1, y1, x2, y2, r), **kw)

    def draw_logo(x: float, y: float, size: float) -> None:
        rr(x, y, x + size, y + size, size * 0.24, fill=ACCENT, outline="#ffffff", width=1, tags=("logo",))
        s = size
        canvas.create_rectangle(x + 0.22 * s, y + 0.17 * s, x + 0.37 * s, y + 0.83 * s, fill="#15181e", outline="", tags=("logo",))
        lw = max(2, int(0.15 * s))
        canvas.create_line(x + 0.34 * s, y + 0.52 * s, x + 0.75 * s, y + 0.19 * s, fill="#15181e", width=lw, capstyle="butt", tags=("logo",))
        canvas.create_line(x + 0.48 * s, y + 0.45 * s, x + 0.82 * s, y + 0.82 * s, fill="#15181e", width=lw, capstyle="butt", tags=("logo",))

    # ---- sidebar (Orbit Deck) ----
    draw_logo(22, 22, 34)
    f_reg = tkfont.Font(family="Segoe UI", size=12)
    f_bold = tkfont.Font(family="Segoe UI", size=12, weight="bold")
    w_reg = f_reg.measure("kevin ")
    canvas.create_text(68, 32, anchor="w", text="kevin ", fill=TEXT, font=f_reg, tags=("logo",))
    canvas.create_text(68 + w_reg, 32, anchor="w", text="hop", fill=TEXT, font=f_bold, tags=("logo",))
    canvas.create_text(68, 51, anchor="w", text=f"v{APP_VERSION}", fill=DIM, font=("Segoe UI", 8), tags=("logo",))

    canvas.create_text(22, 112, anchor="w", text="SETUP", fill=DIM, font=("Segoe UI", 8, "bold"))
    step_items: list[tuple[int, int]] = []
    for i, label in enumerate(("Vorbereiten", "Installieren", "Fertig")):
        y = 146 + i * 38
        if i < 2:
            canvas.create_line(30, y + 8, 30, y + 30, fill="#262d39", width=1)
        dot = canvas.create_oval(25, y - 5, 35, y + 5, fill="#0b0e14", outline="#4a5260", width=1.4)
        txt = canvas.create_text(48, y, anchor="w", text=label, fill=DIM, font=("Segoe UI", 10))
        step_items.append((dot, txt))

    rr(16, 354, 194, 444, 14, fill="#10141b", outline="#252c38", width=1)
    canvas.create_oval(28, 372, 36, 380, fill=ACCENT, outline="")
    canvas.create_text(44, 376, anchor="w", text="Lokal & sicher", fill=TEXT, font=("Segoe UI", 9, "bold"))
    canvas.create_text(28, 398, anchor="nw", text="Keine pers\u00f6nlichen Dateien\nwerden hochgeladen.", fill=DIM, font=("Segoe UI", 8))

    # ---- topbar ----
    canvas.create_text(236, 21, anchor="w", text="Setup", fill=DIM, font=("Segoe UI", 9))
    close_box = rr(658, 8, 684, 34, 8, fill="", outline="", tags=("ui", "win_close"))
    close_l1 = canvas.create_line(667, 17, 675, 25, fill=MUTED, width=2, capstyle="round", tags=("ui", "win_close"))
    close_l2 = canvas.create_line(675, 17, 667, 25, fill=MUTED, width=2, capstyle="round", tags=("ui", "win_close"))

    # ---- heading ----
    canvas.create_text(236, 66, anchor="w", text="Willkommen bei kevin hop", fill=TEXT, font=("Segoe UI", 19, "bold"))
    canvas.create_text(236, 94, anchor="w", text=f"Version {APP_VERSION} installieren", fill=MUTED, font=("Segoe UI", 10))

    # ---- install folder card ----
    rr(236, 116, 674, 218, 16, fill=CARD, outline=CARD_LINE, width=1)
    canvas.create_line(252, 117, 658, 117, fill="#343c4a", width=1)
    canvas.create_text(256, 136, anchor="w", text="INSTALLATIONSORDNER", fill=DIM, font=("Segoe UI", 8, "bold"))
    rr(256, 150, 570, 188, 10, fill=FIELD, outline=FIELD_LINE, width=1)
    dir_var = tk.StringVar(value=str(default_dir))
    entry = tk.Entry(
        canvas,
        textvariable=dir_var,
        bg=FIELD,
        fg=TEXT,
        insertbackground=TEXT,
        relief="flat",
        bd=0,
        highlightthickness=0,
        font=("Segoe UI", 10),
        disabledbackground=FIELD,
        disabledforeground=DIM,
        selectbackground="#3a4352",
        selectforeground=TEXT,
    )
    canvas.create_window(268, 169, anchor="w", window=entry, width=290, height=24)

    # ---- options card ----
    rr(236, 230, 674, 318, 16, fill=CARD, outline=CARD_LINE, width=1)
    canvas.create_line(252, 231, 658, 231, fill="#343c4a", width=1)
    desktop_var = tk.BooleanVar(value=True)
    launch_var = tk.BooleanVar(value=bool(launch_default))
    state = {"busy": False, "installed": False, "finished": False, "launch": bool(launch_default)}

    def make_check(x: float, y: float, label: str, var: tk.BooleanVar) -> None:
        box = rr(x, y, x + 18, y + 18, 5, fill=FIELD, outline="#3a4250", width=1, tags=("ui", "check"))
        mark = canvas.create_line(x + 4.5, y + 9.5, x + 8, y + 13, x + 13.5, y + 5.5, fill=INK, width=2.2, capstyle="round", joinstyle="round", state="hidden", tags=("ui", "check"))
        txt = canvas.create_text(x + 28, y + 9, anchor="w", text=label, fill=TEXT, font=("Segoe UI", 10), tags=("ui", "check"))

        def refresh() -> None:
            if var.get():
                canvas.itemconfigure(box, fill=ACCENT, outline=ACCENT)
                canvas.itemconfigure(mark, state="normal")
            else:
                canvas.itemconfigure(box, fill=FIELD, outline="#3a4250")
                canvas.itemconfigure(mark, state="hidden")

        def toggle(_e=None) -> None:
            if state["busy"] or state["installed"]:
                return
            var.set(not var.get())
            refresh()

        for item in (box, mark, txt):
            canvas.tag_bind(item, "<Button-1>", toggle)
            canvas.tag_bind(item, "<Enter>", lambda e: canvas.configure(cursor="hand2") if not (state["busy"] or state["installed"]) else None)
            canvas.tag_bind(item, "<Leave>", lambda e: canvas.configure(cursor=""))
        refresh()

    make_check(256, 246, "Desktop-Verkn\u00fcpfung erstellen", desktop_var)
    make_check(256, 282, "kevin hop nach der Installation starten", launch_var)

    # ---- progress + status ----
    status_item = canvas.create_text(238, 340, anchor="w", text="Bereit zur Installation.", fill=MUTED, font=("Segoe UI", 9))
    percent_item = canvas.create_text(674, 340, anchor="e", text="0 %", fill=TEXT, font=("Segoe UI", 9, "bold"))
    rr(238, 356, 674, 366, 5, fill="#1a2029", outline="")
    progress_fill = rr(238, 356, 240, 366, 5, fill=ACCENT, outline="", state="hidden")

    def set_status(text: str) -> None:
        canvas.itemconfigure(status_item, text=text)

    def set_progress(pct: float) -> None:
        pct = max(0.0, min(100.0, float(pct)))
        canvas.itemconfigure(percent_item, text=f"{int(round(pct))} %")
        width = 436.0 * pct / 100.0
        if width <= 0.5:
            canvas.itemconfigure(progress_fill, state="hidden")
            return
        x1 = 238.0
        x2 = x1 + width
        r = min(5.0, width / 2.0)
        canvas.coords(progress_fill, *_rr_points(x1, 356, x2, 366, r))
        canvas.itemconfigure(progress_fill, state="normal")

    def set_step(active: int) -> None:
        for i, (dot, txt) in enumerate(step_items):
            if i == active:
                canvas.itemconfigure(dot, fill=ACCENT, outline=ACCENT)
                canvas.itemconfigure(txt, fill=TEXT)
            elif i < active:
                canvas.itemconfigure(dot, fill="#b6bdc9", outline="#b6bdc9")
                canvas.itemconfigure(txt, fill=MUTED)
            else:
                canvas.itemconfigure(dot, fill="#0b0e14", outline="#4a5260")
                canvas.itemconfigure(txt, fill=DIM)
    set_step(0)

    events: queue.Queue = queue.Queue()
    primary_rect = primary_label = cancel_rect = cancel_label = browse_rect = browse_label = 0

    def browse() -> None:
        if state["busy"] or state["installed"]:
            return
        try:
            root.attributes("-topmost", True)
        except Exception:
            pass
        chosen = filedialog.askdirectory(parent=root, initialdir=dir_var.get() or str(default_dir), title="Installationsordner w\u00e4hlen")
        try:
            root.attributes("-topmost", False)
        except Exception:
            pass
        if chosen:
            dir_var.set(str(Path(chosen)))

    def set_busy(busy: bool) -> None:
        state["busy"] = bool(busy)
        if busy:
            canvas.itemconfigure(primary_rect, fill="#2a303b")
            canvas.itemconfigure(primary_label, fill="#7e8795")
            canvas.itemconfigure(cancel_rect, fill="#12161d", outline="#222832")
            canvas.itemconfigure(cancel_label, fill="#5f6775")
            canvas.itemconfigure(browse_rect, fill="#12161d", outline="#222832")
            canvas.itemconfigure(browse_label, fill="#5f6775")
            entry.configure(state="disabled")
            canvas.configure(cursor="")
        elif state["finished"]:
            canvas.itemconfigure(primary_rect, fill=ACCENT, outline="")
            canvas.itemconfigure(primary_label, fill=INK)
            canvas.itemconfigure(cancel_rect, fill="#12161d", outline="#222832")
            canvas.itemconfigure(cancel_label, fill="#5f6775")
            canvas.itemconfigure(browse_rect, fill="#12161d", outline="#222832")
            canvas.itemconfigure(browse_label, fill="#5f6775")
            entry.configure(state="disabled")
        else:
            canvas.itemconfigure(primary_rect, fill=ACCENT, outline="")
            canvas.itemconfigure(primary_label, fill=INK)
            canvas.itemconfigure(cancel_rect, fill="#151a23", outline="#2b3341")
            canvas.itemconfigure(cancel_label, fill="#e8edf4")
            canvas.itemconfigure(browse_rect, fill="#171c25", outline="#2b3341")
            canvas.itemconfigure(browse_label, fill="#e8edf4")
            entry.configure(state="normal")

    def finish() -> None:
        if state["launch"] and state["installed"]:
            _launch_app(Path(dir_var.get().strip() or str(default_dir)))
        root.destroy()

    def cancel() -> None:
        if state["busy"]:
            return
        root.destroy()

    def start_install() -> None:
        if state["busy"]:
            return
        if state["installed"]:
            finish()
            return
        target = Path(dir_var.get().strip() or str(default_dir))
        try:
            payload = _find_payload()
        except Exception as exc:
            messagebox.showerror(APP_NAME, str(exc), parent=root)
            return
        state["finished"] = False
        state["busy"] = True
        set_step(1)
        set_progress(0)
        set_status("Starte Installation \u2026")
        canvas.itemconfigure(primary_label, text="Installiere\u2026")
        set_busy(True)

        def worker() -> None:
            def cb(pct: int, text: str) -> None:
                events.put(("progress", pct, text))

            res = install(payload, target, shortcuts=bool(desktop_var.get()), registry=True, progress=cb)
            events.put(("done", res))

        threading.Thread(target=worker, daemon=True).start()

    def make_button(x1: float, y1: float, x2: float, y2: float, text: str, primary: bool, tag: str) -> tuple[int, int]:
        fill = ACCENT if primary else "#151a23"
        outline = "" if primary else "#2b3341"
        fg = INK if primary else "#e8edf4"
        rect = rr(x1, y1, x2, y2, 12, fill=fill, outline=outline, width=1, tags=("ui", tag))
        label = canvas.create_text((x1 + x2) / 2, (y1 + y2) / 2, text=text, fill=fg, font=("Segoe UI", 10, "bold" if primary else "normal"), tags=("ui", tag))

        def on_click(_e=None) -> None:
            if tag == "primary":
                start_install()
            elif tag == "cancel":
                if not (state["busy"] or state["finished"]):
                    cancel()
            elif tag == "browse":
                browse()

        def enabled() -> bool:
            if tag == "primary":
                return not state["busy"]
            if tag == "cancel":
                return not (state["busy"] or state["finished"])
            return not (state["busy"] or state["installed"])

        def on_enter(_e=None) -> None:
            if not enabled():
                return
            canvas.configure(cursor="hand2")
            if tag == "primary":
                canvas.itemconfigure(rect, fill="#ffffff")
            elif tag == "cancel":
                canvas.itemconfigure(rect, fill="#202733")
            else:
                canvas.itemconfigure(rect, fill="#202733")

        def on_leave(_e=None) -> None:
            canvas.configure(cursor="")
            if tag == "primary":
                canvas.itemconfigure(rect, fill="#2a303b" if state["busy"] else ACCENT)
            elif tag == "cancel":
                canvas.itemconfigure(rect, fill="#12161d" if (state["busy"] or state["finished"]) else "#151a23")
            else:
                canvas.itemconfigure(rect, fill="#12161d" if (state["busy"] or state["installed"]) else "#171c25")

        for item in (rect, label):
            canvas.tag_bind(item, "<Button-1>", on_click)
            canvas.tag_bind(item, "<Enter>", on_enter)
            canvas.tag_bind(item, "<Leave>", on_leave)
        return rect, label

    cancel_rect, cancel_label = make_button(432, 396, 534, 436, "Abbrechen", False, "cancel")
    primary_rect, primary_label = make_button(544, 396, 674, 436, "Installieren", True, "primary")
    browse_rect, browse_label = make_button(578, 150, 658, 188, "\u00c4ndern\u2026", False, "browse")

    # ---- window controls / dragging ----
    def close_enter(_e=None) -> None:
        canvas.configure(cursor="hand2")
        canvas.itemconfigure(close_box, fill="#1d232d")
        canvas.itemconfigure(close_l1, fill=TEXT)
        canvas.itemconfigure(close_l2, fill=TEXT)

    def close_leave(_e=None) -> None:
        canvas.configure(cursor="")
        canvas.itemconfigure(close_box, fill="")
        canvas.itemconfigure(close_l1, fill=MUTED)
        canvas.itemconfigure(close_l2, fill=MUTED)

    for item in (close_box, close_l1, close_l2):
        canvas.tag_bind(item, "<Button-1>", lambda e: cancel())
        canvas.tag_bind(item, "<Enter>", close_enter)
        canvas.tag_bind(item, "<Leave>", close_leave)

    drag = {"x": 0, "y": 0, "active": False}

    def on_press(e) -> None:
        current = canvas.find_withtag("current")
        if current and "ui" in canvas.gettags(current[0]):
            return
        drag["x"] = e.x_root - root.winfo_x()
        drag["y"] = e.y_root - root.winfo_y()
        drag["active"] = True

    def on_motion(e) -> None:
        if drag["active"]:
            root.geometry(f"+{e.x_root - drag['x']}+{e.y_root - drag['y']}")

    def on_release(_e) -> None:
        drag["active"] = False

    canvas.bind("<ButtonPress-1>", on_press)
    canvas.bind("<B1-Motion>", on_motion)
    canvas.bind("<ButtonRelease-1>", on_release)

    def poll() -> None:
        try:
            while True:
                item = events.get_nowait()
                if item[0] == "progress":
                    set_progress(item[1])
                    set_status(item[2])
                elif item[0] == "done":
                    res = item[1]
                    state["busy"] = False
                    if res.get("ok"):
                        state["installed"] = True
                        state["finished"] = True
                        state["launch"] = bool(launch_var.get())
                        set_progress(100)
                        set_step(2)
                        set_status(f"kevin hop {APP_VERSION} wurde installiert.")
                        canvas.itemconfigure(primary_label, text="Fertigstellen")
                        set_busy(False)
                    else:
                        state["finished"] = False
                        set_step(0)
                        set_status("Installation fehlgeschlagen.")
                        canvas.itemconfigure(primary_label, text="Erneut versuchen")
                        set_busy(False)
                        messagebox.showerror(APP_NAME, f"Installation fehlgeschlagen:\n{res.get('error') or 'Unbekannter Fehler'}", parent=root)
        except queue.Empty:
            pass
        root.after(100, poll)

    def on_return(_e=None) -> None:
        if not state["busy"]:
            start_install()

    root.bind("<Escape>", lambda e: cancel())
    root.bind("<Return>", on_return)
    root.protocol("WM_DELETE_WINDOW", cancel)
    root.after(100, poll)

    def apply_window_style() -> None:
        try:
            root.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
            pref = ctypes.c_int(2)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
        except Exception:
            pass

    def focus_window() -> None:
        try:
            root.lift()
            root.focus_force()
        except Exception:
            pass

    root.after(30, apply_window_style)
    root.after(80, focus_window)
    root.mainloop()
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kevin-hop-setup")
    parser.add_argument("--silent", action="store_true")
    parser.add_argument("--update", action="store_true")
    parser.add_argument("--uninstall", action="store_true")
    parser.add_argument("--dir", default="")
    parser.add_argument("--payload", default="")
    parser.add_argument("--no-shortcuts", action="store_true")
    parser.add_argument("--no-registry", action="store_true")
    parser.add_argument("--launch", action="store_true")
    parser.add_argument("--no-launch", action="store_true")
    parser.add_argument("--result", default="")
    args = parser.parse_args(argv)

    shortcuts = not args.no_shortcuts
    registry = not args.no_registry

    if args.uninstall:
        install_dir = Path(args.dir) if args.dir else (_read_install_dir() or _default_install_dir())
        if not args.silent:
            import tkinter as tk
            from tkinter import messagebox

            root = tk.Tk()
            root.withdraw()
            ok = messagebox.askyesno(
                f"{APP_NAME} deinstallieren",
                f"Möchten Sie {APP_NAME} wirklich deinstallieren?\n\n{install_dir}",
                parent=root,
            )
            root.destroy()
            if not ok:
                return 0
        res = uninstall(install_dir, shortcuts=shortcuts, registry=registry)
        _write_result(args.result, res)
        if args.silent:
            return 0 if res.get("ok") else 1
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        if res.get("ok"):
            messagebox.showinfo(APP_NAME, f"{APP_NAME} wurde deinstalliert.", parent=root)
        else:
            messagebox.showerror(APP_NAME, f"Deinstallation fehlgeschlagen:\n{res.get('error')}", parent=root)
        root.destroy()
        return 0 if res.get("ok") else 1

    if args.update:
        install_dir = Path(args.dir) if args.dir else (_read_install_dir() or _default_install_dir())
        launch = not args.no_launch
        try:
            payload = _find_payload(args.payload)
        except Exception as exc:
            _write_result(args.result, {"ok": False, "error": str(exc)})
            return 1
        res = install(payload, install_dir, shortcuts=shortcuts, registry=registry)
        res["launched"] = False
        if res.get("ok") and launch:
            res["launched"] = _launch_app(install_dir)
        _write_result(args.result, res)
        return 0 if res.get("ok") else 1

    if args.silent:
        install_dir = Path(args.dir) if args.dir else (_read_install_dir() or _default_install_dir())
        launch = bool(args.launch and not args.no_launch)
        try:
            payload = _find_payload(args.payload)
        except Exception as exc:
            _write_result(args.result, {"ok": False, "error": str(exc)})
            return 1
        res = install(payload, install_dir, shortcuts=shortcuts, registry=registry)
        res["launched"] = False
        if res.get("ok") and launch:
            res["launched"] = _launch_app(install_dir)
        _write_result(args.result, res)
        return 0 if res.get("ok") else 1

    return _run_gui(Path(args.dir) if args.dir else _default_install_dir(), launch_default=not args.no_launch)


if __name__ == "__main__":
    raise SystemExit(main())
