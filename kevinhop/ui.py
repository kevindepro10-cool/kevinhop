"""kevin hop, control center.

Two screens on one canvas: the run view and the design view. Everything is
drawn: glass panels, gradient buttons, a rotating icosahedron, a token meter.
The animation layer is redrawn at 20 fps on top of the static chrome.
"""

from __future__ import annotations

import math
import os
import time
import tkinter as tk
import traceback
from tkinter import colorchooser
from tkinter import font as tkfont

from .config import config_dir
from .glass import Glass
from .theme import PRESETS, DEFAULT, Theme, blend, readable_on
from .tokens import grouped, human

SB = 78
P = 24
TICK = 80


def pick_font(root: tk.Misc, candidates: list[str], fallback: str) -> str:
    available = {f.lower() for f in tkfont.families(root)}
    for name in candidates:
        if name.lower() in available:
            return name
    return fallback


class App:
    def __init__(self, root: tk.Tk, engine):
        self.root = root
        self.engine = engine
        self.screen = "home"
        self.phase = 0.0
        self.hot = ""
        self.zones: list[tuple[str, float, float, float, float]] = []
        self.buttons = []
        self.sig = None
        self.cursor = (0, 0)
        self.last_draw = 0.0
        self._resize_job = None
        self.frame = 0
        self.pulse = None
        self.shimmer = None

        self.display = pick_font(root, ["Segoe UI Variable Display", "Segoe UI", "Inter"], "Segoe UI")
        self.body = pick_font(root, ["Segoe UI Variable Text", "Segoe UI", "Inter"], "Segoe UI")
        self.mono = pick_font(root, ["Cascadia Mono", "Cascadia Code", "Consolas"], "Consolas")

        self.root.report_callback_exception = self._tk_error
        self._window()
        self._canvas()
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self._draw()
        self._tick()

    def _tk_error(self, exc, val, tb):
        self._err(exc, val, tb)

    def _close(self):
        try:
            self.engine.shutdown()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass

    # -- window ----------------------------------------------------------
    def _window(self):
        self.root.title("kevin hop")
        self.root.configure(bg=self.engine.theme.bg)
        self.root.geometry("1180x860")
        self.root.minsize(1040, 760)
        if os.name == "nt":
            try:
                import ctypes

                self.root.update_idletasks()
                hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
                flag = ctypes.c_int(1)
                for attr in (20, 19):
                    ctypes.windll.dwmapi.DwmSetWindowAttribute(
                        hwnd, attr, ctypes.byref(flag), ctypes.sizeof(flag))
            except Exception:
                pass

    def _canvas(self):
        self.c = tk.Canvas(self.root, bg=self.engine.theme.bg, highlightthickness=0, bd=0)
        self.c.pack(fill="both", expand=True)
        self.c.bind("<Configure>", self._configured)
        self.c.bind("<Motion>", self._motion)

    def _configured(self, _event=None):
        # Rebuilding every canvas item on each resize event makes the window
        # stutter while the mouse drags an edge. Wait for the drag to settle.
        if self._resize_job is not None:
            try:
                self.root.after_cancel(self._resize_job)
            except Exception:
                pass
        self._resize_job = self.root.after(90, self._resize_done)

    def _resize_done(self):
        self._resize_job = None
        self._draw()

    def _motion(self, event):
        self.cursor = (event.x, event.y)
        hot = ""
        for name, x0, y0, x1, y1 in self.zones:
            if x0 <= event.x <= x1 and y0 <= event.y <= y1:
                hot = name
        if hot != self.hot:
            self.hot = hot

    # -- shell -----------------------------------------------------------
    def _draw(self, _event=None):
        snap = self.engine.snapshot()
        w = self.c.winfo_width()
        h = self.c.winfo_height()
        if w < 200:
            return
        t = self.engine.theme
        self.root.configure(bg=t.bg)
        self.c.configure(bg=t.bg)
        self.k = Glass(self.c, t, t.bg)
        self.c.delete("all")
        self.buttons = []
        self.zones = []
        self.pulse = None
        self.shimmer = None
        self.hero_solid = None
        self.side_solid = None

        self._sidebar(w, h, t)

        x0 = SB + P
        x1 = w - P
        if self.screen == "home":
            self._home(x0, x1, h, snap, t)
        else:
            self._design(x0, x1, h, t)

        self.sig = self._signature(snap)

    def _sidebar(self, w, h, t):
        k = self.k
        k.rr(0, 0, SB, h, 0, fill=t.surface, outline="")
        self.c.create_line(SB, 0, SB, h, fill=t.edge)

        items = [("home", 128), ("design", 186)]
        for name, y in items:
            active = self.screen == name
            if active:
                k.rr(14, y - 20, SB - 14, y + 20, 12, fill=t.wash, outline="")
                k.rr(14, y - 12, 16, y + 12, 1, fill=t.c1, outline="")
            col = t.c1 if active else t.muted
            self._glyph(name, SB / 2, y, col)
            self.c.tag_bind(f"nav{name}", "<ButtonRelease-1>",
                            lambda _e, s=name: self._nav(s))
            self.c.tag_bind(f"nav{name}", "<Enter>",
                            lambda _e: self.c.configure(cursor="hand2"))
            self.c.tag_bind(f"nav{name}", "<Leave>",
                            lambda _e: self.c.configure(cursor=""))

        self.c.create_text(SB / 2, h - 26, text="v1", fill=t.muted,
                           font=(self.mono, 7))

        self.side_solid = k.solid(SB / 2, 44, 13, self.phase * 0.6, self.phase * 0.9,
                                  tint=t.c1)

    def _glyph(self, name, cx, cy, color):
        tag = f"nav{name}"
        if name == "home":
            self.c.create_polygon(cx, cy - 9, cx + 9, cy - 1, cx + 6, cy - 1,
                                  cx + 6, cy + 8, cx - 6, cy + 8, cx - 6, cy - 1,
                                  cx - 9, cy - 1, fill=color, outline="", tags=(tag,))
        else:
            self.c.create_oval(cx - 9, cy - 7, cx + 1, cy + 3, fill=color,
                               outline="", tags=(tag,))
            self.c.create_oval(cx - 1, cy - 3, cx + 9, cy + 7, fill=color,
                               outline="", tags=(tag,))

    def _nav(self, screen):
        self.screen = screen
        self.hot = ""
        self._draw()

    # -- home ------------------------------------------------------------
    def _home(self, x0, x1, h, snap, t):
        k = self.k
        cw = x1 - x0

        # header
        k.text(x0, 34, "kevin hop", fill=t.ink, font=(self.display, 21, "bold"))
        k.text(x0 + 148, 35, "dein opencode, deine ip, dein chat", fill=t.muted,
               font=(self.body, 9))
        self._status_pill(x1 - 168, 22, snap, t)

        # hero
        hy0, hy1 = 66, 236
        hot = self.hot == "hero"
        k.panel(x0, hy0, x1, hy1, 22, hot=hot, glow=hot)
        self.zones.append(("hero", x0, hy0, x1, hy1))

        self.hero_solid = k.solid(x0 + 76, (hy0 + hy1) / 2 + 4, 30,
                                  self.phase * 0.55, self.phase * 0.85, tint=t.c1)

        k.text(x0 + 156, hy0 + 66, snap["status"], fill=t.ink,
               font=(self.display, 19, "bold"))
        sub = {
            "ok": "beobachtet das log, nichts zu tun",
            "busy": "arbeitet, kurz warten",
            "bad": "ein teil braucht aufmerksamkeit",
            "idle": "watcher ist aus",
        }.get(snap["level"], "")
        k.text(x0 + 156, hy0 + 92, sub, fill=t.muted, font=(self.body, 9))

        bx = x0 + 156
        k.rr(bx, hy0 + 110, bx + 132, hy0 + 142, 10, fill=t.surface_2, outline=t.edge)
        k.text(bx + 14, hy0 + 126, f"{snap['hops']} hops", fill=t.ink,
               font=(self.mono, 9))
        k.rr(bx + 142, hy0 + 110, bx + 262, hy0 + 142, 10, fill=t.surface_2, outline=t.edge)
        k.text(bx + 156, hy0 + 126, snap["warp"], fill=t.dim, font=(self.mono, 9))

        ax = x1 - 26
        k.text(ax, hy0 + 46, "AUSGANGS-IP", fill=t.muted, font=(self.body, 7, "bold"),
               anchor="e")
        known = snap["address"] not in ("", "-")
        k.text(ax, hy0 + 76, snap["address"] if known else "noch nicht gelesen",
               fill=t.ink if known else t.muted, anchor="e",
               font=(self.mono, 15, "bold") if known else (self.body, 10))
        k.text(ax, hy0 + 100, f"tunnel {snap['warp']}", fill=t.dim,
               font=(self.mono, 8), anchor="e")

        # buttons
        by0, by1 = 250, 294
        bw = (cw - 3 * 12) / 4
        specs = [
            ("OpenCode starten", self.engine.launch_opencode, "solid", "b0"),
            ("Neue IP", self.engine.hop_now, "soft", "b1"),
            ("Alles reparieren", self.engine.fix_everything, "ghost", "b2"),
            ("Chat komprimieren", self.engine.compress_now, "soft", "b3"),
        ]
        for i, (label, cmd, variant, tag) in enumerate(specs):
            bx0 = x0 + i * (bw + 12)
            self.buttons.append(k.button(bx0, by0, bx0 + bw, by1, label, cmd,
                                         variant, (self.body, 10), tag))

        # two panels
        py0, py1 = 308, h - P
        left_w = cw * 0.575
        self._token_panel(x0, py0, x0 + left_w, py1, snap, t)
        self._event_panel(x0 + left_w + 12, py0, x1, py1, snap, t)

    def _status_pill(self, x, y, snap, t):
        k = self.k
        color = {"ok": t.ok, "busy": t.warn, "bad": t.bad, "idle": t.muted}.get(
            snap["level"], t.muted)
        k.rr(x, y, x + 168, y + 34, 17, fill=t.surface_2, outline=t.edge)
        label = {"ok": "LIVE", "busy": "ARBEITET", "bad": "PRÜFEN", "idle": "AUS"}.get(
            snap["level"], "AUS")
        px, py = x + 24, y + 17
        halos = []
        for alpha in (0.25, 0.4, 0.55):
            halos.append(self.c.create_oval(px - 4, py - 4, px + 4, py + 4, outline="",
                                             fill=blend(t.surface_2, color, alpha)))
        dot = self.c.create_oval(px - 4, py - 4, px + 4, py + 4, fill=color, outline="")
        k.text(x + 40, y + 17, label, fill=color, font=(self.mono, 8, "bold"))
        self.pulse = (px, py, halos, dot)

    def _token_panel(self, x0, y0, x1, y1, snap, t):
        k = self.k
        tk_ = snap["tokens"]
        hot = self.hot == "tokens"
        k.panel(x0, y0, x1, y1, 22, hot=hot, glow=hot)
        self.zones.append(("tokens", x0, y0, x1, y1))
        px = x0 + 24

        k.text(px, y0 + 28, "CHAT-FORTSCHRITT", fill=t.ink, font=(self.body, 9, "bold"))
        k.text(px, y0 + 50, "Aktueller Chat — Tokens, Kontext und Kompression.",
               fill=t.dim, font=(self.body, 9))

        k.rr(px, y0 + 66, px + 118, y0 + 96, 9, fill=t.wash,
             outline=blend(t.edge, t.c1, 0.4))
        k.text(px + 14, y0 + 81, "Token Farm", fill=t.c1, font=(self.body, 9, "bold"))

        k.text(px, y0 + 122, "ANZAHL BENUTZTER TOKENS", fill=t.muted,
               font=(self.body, 7, "bold"))
        k.text(px, y0 + 156, grouped(tk_["total"]), fill=t.ink,
               font=(self.display, 27, "bold"))

        # four stats, right of the big number
        sx = x0 + (x1 - x0) * 0.52
        sw = ((x1 - 24) - sx - 10) / 2
        stats = [
            ("INPUT", human(tk_["input"])),
            ("OUTPUT", human(tk_["output"])),
            ("DENKEN", human(tk_["thinking"])),
            ("KOMPR.", str(tk_["compactions"])),
        ]
        for i, (name, value) in enumerate(stats):
            cx0 = sx + (i % 2) * (sw + 10)
            cy0 = y0 + 108 + (i // 2) * 52
            k.rr(cx0, cy0, cx0 + sw, cy0 + 44, 10, fill=t.surface_2, outline=t.edge)
            k.text(cx0 + 12, cy0 + 15, name, fill=t.muted, font=(self.body, 6, "bold"))
            k.text(cx0 + 12, cy0 + 31, value, fill=t.ink, font=(self.mono, 10, "bold"))

        # context meter
        my = y0 + 226
        limit = tk_["context_limit"]
        used = tk_["context"]
        pct = tk_["ratio"] * 100
        k.text(px, my, "KONTEXTFENSTER", fill=t.muted, font=(self.body, 7, "bold"))
        k.text(x1 - 24, my, f"{pct:.1f} %  ·  {grouped(used)} / {grouped(limit)} Tokens",
               fill=t.dim, font=(self.mono, 8), anchor="e")
        k.meter(px, my + 16, x1 - 24, my + 26, tk_["ratio"], tag="meter")
        self.meter_rect = (px, my + 16, x1 - 24, my + 26)
        self.shimmer = self.c.create_rectangle(px, my + 17, px + 36, my + 25,
                                               fill=blend(t.c1, "#FFFFFF", 0.45),
                                               outline="", stipple="gray50")
        marker = px + (x1 - 24 - px) * (tk_["compact_at"] / max(1, limit))
        self.c.create_line(marker, my + 12, marker, my + 30, fill=t.ink, width=1)
        k.text(px, my + 40, f"Automatische Kompression ab {human(tk_['compact_at'])} Tokens",
               fill=t.muted, font=(self.body, 8))
        k.text(x1 - 24, my + 40, f"Grenze {human(limit)}", fill=t.muted,
               font=(self.body, 8), anchor="e")

        # context history sparkline
        sy0, sy1 = my + 62, y1 - 148
        if sy1 - sy0 > 34:
            k.text(px, sy0, "KONTEXT-VERLAUF", fill=t.muted, font=(self.body, 7, "bold"))
            gx0, gx1 = px, x1 - 24
            gy0, gy1 = sy0 + 14, sy1 - 6
            k.rr(gx0, gy0, gx1, gy1, 10, fill=t.surface_2, outline=t.edge)
            history = tk_["history"]
            top = max(1, max(history) if history else 1)
            if len(history) >= 2:
                step = (gx1 - gx0 - 20) / max(1, len(history) - 1)
                pts = []
                for i, value in enumerate(history):
                    ratio = min(1.0, value / max(top, tk_["context_limit"] or 1))
                    pts.append((gx0 + 10 + i * step, gy1 - 8 - ratio * (gy1 - gy0 - 16)))
                flat = [c for p in pts for c in p]
                self.c.create_line(*flat, fill=t.c1, width=2, smooth=True,
                                   tags=("spark",))
                self.c.create_oval(pts[-1][0] - 3, pts[-1][1] - 3, pts[-1][0] + 3,
                                   pts[-1][1] + 3, fill=t.c2, outline="",
                                   tags=("spark",))
            else:
                k.text((gx0 + gx1) / 2, (gy0 + gy1) / 2,
                       "noch keine Token-Daten im Log", fill=t.muted,
                       font=(self.body, 8), anchor="center")

        # bottom block
        by = y1 - 46
        k.text(px, y1 - 130, "Neue IP, Banner weg, Chat komprimiert — danach tippst du weiter.",
               fill=t.dim, font=(self.body, 8))
        k.text(px, y1 - 104, "Limit-Banner automatisch entfernen", fill=t.ink,
               font=(self.body, 9, "bold"))
        k.text(px, y1 - 86, "Nach dem Hop wird OpenCode Desktop einmal neu gestartet.",
               fill=t.muted, font=(self.body, 8))
        self.toggle = k.toggle(x1 - 24 - 52, y1 - 110, 52, 26, snap["banner"],
                               self.engine.set_banner, "tog")
        self.buttons.append(k.button(x1 - 24 - 196, by, x1 - 24, by + 36,
                                     "Chat jetzt komprimieren", self.engine.compress_now,
                                     "solid", (self.body, 9), "b4"))

    def _event_panel(self, x0, y0, x1, y1, snap, t):
        k = self.k
        hot = self.hot == "events"
        k.panel(x0, y0, x1, y1, 22, hot=hot, glow=hot)
        self.zones.append(("events", x0, y0, x1, y1))
        px = x0 + 24

        k.text(px, y0 + 28, "EREIGNISSE", fill=t.ink, font=(self.body, 9, "bold"))
        k.text(px, y0 + 50, "Neue IPs, Limits und Kompressionen — live.", fill=t.dim,
               font=(self.body, 9))

        count = len(snap["lines"])
        k.rr(x1 - 24 - 34, y0 + 16, x1 - 24, y0 + 42, 9, fill=t.surface_2, outline=t.edge)
        k.text(x1 - 24 - 17, y0 + 29, str(count), fill=t.dim, font=(self.mono, 8),
               anchor="center")

        lines = snap["lines"][-11:]
        if not lines:
            k.rr(px, y0 + 70, x1 - 24, y1 - 24, 14, fill=t.surface_2,
                 outline=blend(t.edge, t.c1, 0.25))
            k.text((px + x1 - 24) / 2, (y0 + 70 + y1 - 24) / 2,
                   "Noch keine Ereignisse.\nSobald ein Limit auftaucht, erscheint es hier.",
                   fill=t.muted, font=(self.body, 9), anchor="center")
            return

        y = y0 + 76
        for line in lines:
            if y > y1 - 20:
                break
            stamp, _, message = line.partition("  ")
            low = message.lower()
            color = t.muted
            if any(w in low for w in ("fehl", "failed", "bad ", "unten")):
                color = t.bad
            elif any(w in low for w in ("limit", "komprim", "hop", "neu gestartet")):
                color = t.c1
            elif any(w in low for w in ("ok", "gesendet", "beobachtet", "gestartet")):
                color = t.ok
            self.c.create_oval(px, y - 2, px + 5, y + 3, fill=color, outline="")
            k.text(px + 14, y, message[:58], fill=t.dim, font=(self.body, 8))
            k.text(x1 - 24, y, stamp, fill=t.muted, font=(self.mono, 7), anchor="e")
            y += 22

    # -- design ----------------------------------------------------------
    def _design(self, x0, x1, h, t):
        k = self.k
        cw = x1 - x0

        k.text(x0, 34, "DEIN DESIGN", fill=t.c1, font=(self.display, 19, "bold"))
        k.text(x1, 34, "Farbe 1 + Farbe 2", fill=t.muted, font=(self.body, 9), anchor="e")
        k.text(x0, 58, "Alles im Fenster leitet sich aus diesen zwei Farben ab.",
               fill=t.dim, font=(self.body, 9))

        cards = [
            ("Farbe 1", "Akzent & Grundton", t.c1),
            ("Farbe 2", "Verlauf & Highlights", t.c2),
        ]
        y = 76
        for index, (name, sub, value) in enumerate(cards):
            tag = f"pick{index}"
            hot = self.hot == f"c{index}"
            k.panel(x0, y, x1, y + 86, 18, hot=hot, glow=hot, tag=tag)
            self.zones.append((f"c{index}", x0, y, x1, y + 86))

            self.c.create_rectangle(x0 + 20, y + 19, x0 + 68, y + 67,
                                    fill=value, outline=blend(value, "#FFFFFF", 0.25),
                                    width=1, tags=(tag,))
            self.c.create_rectangle(x0 + 20, y + 19, x0 + 68, y + 34,
                                    fill=blend(value, "#FFFFFF", 0.18), outline="",
                                    tags=(tag,))
            k.text(x0 + 84, y + 32, name, fill=t.ink, font=(self.body, 11, "bold"),
                   tag=tag)
            k.text(x0 + 84, y + 54, sub, fill=t.muted, font=(self.body, 9), tag=tag)
            k.text(x1 - 20, y + 43, value.upper(), fill=t.dim, font=(self.mono, 11),
                   anchor="e", tag=tag)

            self.c.tag_bind(tag, "<ButtonRelease-1>",
                            lambda _e, i=index: self._pick(i))
            self.c.tag_bind(tag, "<Enter>",
                            lambda _e: self.c.configure(cursor="hand2"))
            self.c.tag_bind(tag, "<Leave>",
                            lambda _e: self.c.configure(cursor=""))
            y += 98

        # presets
        k.text(x0, y + 24, "VORLAGEN", fill=t.muted, font=(self.body, 7, "bold"))
        gy = y + 36
        cols = 4
        cell_w = (cw - 3 * 10) / cols
        cell_h = 84
        for i, (name, c1, c2) in enumerate(PRESETS):
            cx0 = x0 + (i % cols) * (cell_w + 10)
            cy0 = gy + (i // cols) * (cell_h + 10)
            tag = f"preset{i}"
            active = (c1.lower() == t.c1.lower() and c2.lower() == t.c2.lower())
            hot = self.hot == f"p{i}"
            k.rr(cx0, cy0, cx0 + cell_w, cy0 + cell_h, 16,
                 fill=t.wash if active else t.surface_2,
                 outline=t.c1 if active else (t.edge_hi if hot else t.edge), width=1,
                 tags=(tag,))
            mid_x = cx0 + cell_w / 2
            self.c.create_oval(mid_x - 26, cy0 + 20, mid_x - 4, cy0 + 42,
                               fill=c1, outline="", tags=(tag,))
            self.c.create_oval(mid_x - 2, cy0 + 20, mid_x + 20, cy0 + 42,
                               fill=c2, outline="", tags=(tag,))
            k.text(mid_x - 3, cy0 + 60, name, fill=t.ink if active else t.dim,
                   font=(self.body, 9, "bold"), anchor="center", tag=tag)

            self.c.tag_bind(tag, "<ButtonRelease-1>",
                            lambda _e, a=c1, b=c2: self._apply(a, b))
            self.c.tag_bind(tag, "<Enter>",
                            lambda _e: self.c.configure(cursor="hand2"))
            self.c.tag_bind(tag, "<Leave>",
                            lambda _e: self.c.configure(cursor=""))
            self.zones.append((f"p{i}", cx0, cy0, cx0 + cell_w, cy0 + cell_h))

        y = gy + 2 * (cell_h + 10) + 8

        self.buttons.append(k.button(x0, y, x0 + 260, y + 40, "Standard wiederherstellen",
                                     lambda: self._apply(*DEFAULT), "ghost",
                                     (self.body, 9), "b5"))

        # live preview
        py0 = y + 56
        py1 = h - P
        if py1 - py0 > 120:
            k.panel(x0, py0, x1, py1, 20)
            k.text(x0 + 24, py0 + 26, "VORSCHAU", fill=t.muted, font=(self.body, 7, "bold"))
            self.buttons.append(k.button(x0 + 24, py0 + 44, x0 + 24 + 190, py0 + 84,
                                         "So sieht es aus", None, "solid",
                                         (self.body, 10), "b6"))
            self.buttons.append(k.button(x0 + 224, py0 + 44, x0 + 224 + 190, py0 + 84,
                                         "Und so", None, "soft", (self.body, 10), "b7"))
            bx0 = x0 + 440
            bw = (x1 - 24 - bx0)
            if bw > 120:
                k.meter(bx0, py0 + 60, x1 - 24, py0 + 74, 0.72, tag="meter")
                k.text(bx0, py0 + 92, "Verlauf aus Farbe 1 und Farbe 2", fill=t.muted,
                       font=(self.body, 8))

    # -- theme -----------------------------------------------------------
    def _pick(self, index):
        current = self.engine.theme.c1 if index == 0 else self.engine.theme.c2
        chosen = colorchooser.askcolor(color=current, parent=self.root,
                                       title=f"Farbe {index + 1}")
        if not chosen or not chosen[1]:
            return
        if index == 0:
            self._apply(chosen[1], self.engine.theme.c2)
        else:
            self._apply(self.engine.theme.c1, chosen[1])

    def _apply(self, c1, c2):
        self.engine.set_theme(c1, c2)
        self._draw()

    # -- loop ------------------------------------------------------------
    def _signature(self, snap):
        tk_ = snap["tokens"]
        return (
            self.screen, snap["status"], snap["level"], snap["address"], snap["warp"],
            snap["hops"], snap["banner"], snap["running"],
            tk_["total"] // 5000, tk_["context"] // 5000, tk_["compactions"],
            len(snap["lines"]), snap["c1"], snap["c2"], self.hot,
            self.c.winfo_width(), self.c.winfo_height(),
        )

    def _tick(self):
        try:
            self.phase += 0.09
            now = time.monotonic()
            snap = self.engine.snapshot()
            if self._signature(snap) != self.sig and now - self.last_draw > 0.10:
                self.last_draw = now
                self._draw()
            self._anim(snap)
        except Exception:
            self._err()
        finally:
            self.root.after(TICK, self._tick)

    def _err(self, exc=None, val=None, tb=None):
        now = time.monotonic()
        if now - getattr(self, "_last_err", 0.0) < 5.0:
            return
        self._last_err = now
        try:
            path = config_dir() / "error.log"
            with open(path, "a", encoding="utf-8", errors="replace") as fh:
                fh.write(time.strftime("%Y-%m-%d %H:%M:%S") + "\n")
                if exc is not None:
                    traceback.print_exception(exc, val, tb, file=fh)
                else:
                    traceback.print_exc(file=fh)
                fh.write("\n")
        except OSError:
            pass

    def _anim(self, snap):
        if self.c.winfo_width() < 200 or self.root.state() == "iconic":
            return
        self.frame += 1
        t = self.engine.theme

        # the mark in the sidebar turns at a third of the hero's rate
        if self.frame % 3 == 0:
            side = self.side_solid
            if side is not None:
                side.place(SB / 2, 44, 13, self.phase * 0.6, self.phase * 0.9, tint=t.c1)

        if self.screen == "home":
            hero = self.hero_solid
            if hero is not None:
                hero.place(SB + P + 76, 151 + 4, 30, self.phase * 0.55,
                           self.phase * 0.85, tint=t.c1)

            pulse = self.pulse
            if pulse:
                px, py, halos, dot = pulse
                for i, item in enumerate(halos):
                    r = 4 + i * 2 + (math.sin(self.phase) + 1) * 0.8
                    self.c.coords(item, px - r, py - r, px + r, py + r)
                self.c.coords(dot, px - 4, py - 4, px + 4, py + 4)

            rect = getattr(self, "meter_rect", None)
            shimmer = self.shimmer
            if rect and shimmer is not None:
                x0, y0, x1, y1 = rect
                span = x1 - x0
                if span > 40:
                    pos = x0 + (math.sin(self.phase * 0.8) * 0.5 + 0.5) * span
                    self.c.coords(shimmer, pos - 18, y0 + 1, pos + 18, y1 - 1)




def run(engine) -> None:
    root = tk.Tk()
    App(root, engine)
    engine.start()
    root.mainloop()




