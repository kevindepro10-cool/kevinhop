"""Palette, presets, and the two-colour theme the whole app derives from."""

from __future__ import annotations

import json
from pathlib import Path

from . import config

PRESETS = [
    ("Lila", "#A855F7", "#D946EF"),
    ("Rot", "#EF4444", "#F97316"),
    ("Blau", "#3B82F6", "#22D3EE"),
    ("Smaragd", "#10B981", "#34D399"),
    ("Gold", "#F6C846", "#FFD43B"),
    ("Pink", "#EC4899", "#F472B6"),
    ("Cyan", "#06B6D4", "#38BDF8"),
    ("Orange", "#F97316", "#FBBF24"),
]

DEFAULT = ("#F6C846", "#FFD43B")


def rgb(value: str) -> tuple[int, int, int]:
    h = value.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def hexof(r: int, g: int, b: int) -> str:
    return "#%02x%02x%02x" % (
        max(0, min(255, round(r))),
        max(0, min(255, round(g))),
        max(0, min(255, round(b))),
    )


def blend(a: str, b: str, t: float) -> str:
    t = max(0.0, min(1.0, t))
    ar, ag, ab = rgb(a)
    br, bg, bb = rgb(b)
    return hexof(ar + (br - ar) * t, ag + (bg - ag) * t, ab + (bb - ab) * t)


def luminance(value: str) -> float:
    r, g, b = rgb(value)
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0


def readable_on(value: str) -> str:
    return "#0A0B0C" if luminance(value) > 0.55 else "#FFFFFF"


class Theme:
    def __init__(self, c1: str = DEFAULT[0], c2: str = DEFAULT[1]):
        self.c1 = c1 if _valid(c1) else DEFAULT[0]
        self.c2 = c2 if _valid(c2) else DEFAULT[1]

        self.bg = "#08090B"
        self.surface = "#101216"
        self.surface_2 = "#161A1F"
        self.surface_3 = "#1C2127"
        self.edge = "#242A31"
        self.edge_hi = "#333B44"
        self.ink = "#F3F6F8"
        self.dim = "#98A4AE"
        self.muted = "#5E6A74"
        self.ok = "#3DDC84"
        self.warn = "#E3A83B"
        self.bad = "#E4574C"

        self.accent = self.c1
        self.accent_2 = self.c2
        self.on_accent = readable_on(self.c1)
        self.glow_1 = blend(self.bg, self.c1, 0.06)
        self.glow_2 = blend(self.bg, self.c1, 0.12)
        self.glow_3 = blend(self.bg, self.c1, 0.20)
        self.wash = blend(self.surface, self.c1, 0.07)

    def gradient(self, steps: int) -> list[str]:
        return [blend(self.c1, self.c2, i / max(1, steps - 1)) for i in range(steps)]


def _valid(value: str) -> bool:
    try:
        rgb(value)
    except (ValueError, IndexError):
        return False
    return len(value.lstrip("#")) in (3, 6)


def theme_path() -> Path:
    return config.config_dir() / "theme.json"


def load() -> Theme:
    path = theme_path()
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return Theme(data.get("c1", DEFAULT[0]), data.get("c2", DEFAULT[1]))
        except (OSError, json.JSONDecodeError, AttributeError):
            pass
    return Theme()


def save(theme: Theme) -> Path:
    path = theme_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"c1": theme.c1, "c2": theme.c2}, indent=2), encoding="utf-8")
    return path
