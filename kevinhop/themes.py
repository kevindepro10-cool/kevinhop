"""Colour themes for kevin hop's web UI.

Each theme overrides openhop's :root design tokens (and the few hard-coded
amber/surface tints in its stylesheet) so the layout and branding stay 1:1
while the whole interface follows the selected palette.  The default
"amber" theme emits openhop's original values byte-for-byte, so the stock
look is unchanged.
"""

from __future__ import annotations

import re
import time
import unicodedata

from .theme import blend, hexof, luminance, readable_on, rgb

DEFAULT_ID = "liquid-glass"
MAX_CUSTOM = 24
DEFAULT_CUSTOM = {"accent": "#8b5cf6", "accent2": "#22d3ee", "bg": "#0e1118", "mode": "glass"}
CUSTOM_ID_RE = re.compile(r"^custom-[a-z0-9][a-z0-9-]{0,47}$")
_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")

_STATUS = {
    "--ok": "#3fb97a",
    "--ok-text": "#8edcb1",
    "--ok-soft": "rgba(63, 185, 122, 0.11)",
    "--ok-line": "rgba(63, 185, 122, 0.40)",
    "--warn": "#f07d3a",
    "--warn-text": "#ffb185",
    "--warn-soft": "rgba(240, 125, 58, 0.11)",
    "--warn-line": "rgba(240, 125, 58, 0.42)",
    "--bad": "#e5534b",
    "--bad-text": "#ffa29b",
    "--bad-soft": "rgba(229, 83, 75, 0.12)",
    "--bad-line": "rgba(229, 83, 75, 0.48)",
    "--info": "#6fa8d6",
    "--info-text": "#b4d4ef",
    "--info-soft": "rgba(111, 168, 214, 0.11)",
    "--info-line": "rgba(111, 168, 214, 0.42)",
}


def _rgba(value: str, alpha: float) -> str:
    r, g, b = rgb(value)
    return f"rgba({r}, {g}, {b}, {alpha:g})"


def _rgb_triplet(value: str) -> str:
    r, g, b = rgb(value)
    return f"{r}, {g}, {b}"


# ---------------------------------------------------------------------------
# Specs (compact palettes; everything else is derived)
# ---------------------------------------------------------------------------
# Liquid Glass is strictly monochrome: status tones are shades of white/grey.
_GLASS_STATUS = {
    "--ok": "#f1f4f8",
    "--ok-text": "#f7f9fc",
    "--ok-soft": "rgba(255, 255, 255, 0.12)",
    "--ok-line": "rgba(255, 255, 255, 0.34)",
    "--warn": "#b9c1cd",
    "--warn-text": "#e3e8ef",
    "--warn-soft": "rgba(255, 255, 255, 0.085)",
    "--warn-line": "rgba(255, 255, 255, 0.26)",
    "--bad": "#8a93a1",
    "--bad-text": "#cfd6e0",
    "--bad-soft": "rgba(255, 255, 255, 0.065)",
    "--bad-line": "rgba(255, 255, 255, 0.22)",
    "--info": "#c9d0db",
    "--info-text": "#edf1f6",
    "--info-soft": "rgba(255, 255, 255, 0.095)",
    "--info-line": "rgba(255, 255, 255, 0.28)",
}

_SPECS = [
    {
        "id": "liquid-glass",
        "name": "Liquid Glass",
        "tagline": "frosted monochrome",
        "bg": "#07090d",
        "bg_deep": "#030406",
        "surface": "#15181e",
        "surface_2": "#1e222a",
        "surface_3": "#2b303a",
        "text": "#f4f6f9",
        "muted": "#b6bdc9",
        "dim": "#7e8795",
        "accent": "#eef2f7",
        "accent_hi": "#ffffff",
        "accent_lo": "#b8c1cf",
        "accent_text": "#f7f9fc",
        "ink": "#0a0c10",
        "paper": "#f8fafc",
    },
    {
        "id": "amber",
        "name": "Amber",
        "tagline": "openhop classic",
        "bg": "#151619",
        "bg_deep": "#101113",
        "surface": "#1d1f23",
        "surface_2": "#24262b",
        "surface_3": "#2c2f35",
        "text": "#ecebe4",
        "muted": "#a8a59b",
        "dim": "#7a776f",
        "accent": "#f2b318",
        "accent_hi": "#ffc535",
        "accent_lo": "#d99f0e",
        "accent_text": "#f7cc5c",
        "ink": "#1f2125",
        "paper": "#efede6",
    },
    {
        "id": "midnight",
        "name": "Midnight",
        "tagline": "deep navy blue",
        "bg": "#0d1220",
        "bg_deep": "#080c16",
        "surface": "#141b2c",
        "surface_2": "#1a2338",
        "surface_3": "#212c45",
        "text": "#e6edf8",
        "muted": "#9aa8bf",
        "dim": "#6b7a92",
        "accent": "#4f8cff",
        "accent_hi": "#7aa9ff",
        "accent_lo": "#3a70d8",
        "accent_text": "#a3c2ff",
        "ink": "#081022",
        "paper": "#f0f5ff",
    },
    {
        "id": "ocean",
        "name": "Ocean",
        "tagline": "cool teal depths",
        "bg": "#0c171a",
        "bg_deep": "#071113",
        "surface": "#12242a",
        "surface_2": "#183038",
        "surface_3": "#1f3d47",
        "text": "#e2f2f4",
        "muted": "#93b3b8",
        "dim": "#64858b",
        "accent": "#22b8cf",
        "accent_hi": "#55d8ea",
        "accent_lo": "#1695aa",
        "accent_text": "#86e6f2",
        "ink": "#052026",
        "paper": "#eaf9fb",
    },
    {
        "id": "emerald",
        "name": "Emerald",
        "tagline": "forest green",
        "bg": "#0e1713",
        "bg_deep": "#08120d",
        "surface": "#14241c",
        "surface_2": "#1a3026",
        "surface_3": "#213d30",
        "text": "#e6f3ec",
        "muted": "#9cb8a9",
        "dim": "#6c8a7b",
        "accent": "#2fbf71",
        "accent_hi": "#5cdb93",
        "accent_lo": "#1f9c59",
        "accent_text": "#88e8b1",
        "ink": "#052414",
        "paper": "#effaf4",
    },
    {
        "id": "violet",
        "name": "Violet",
        "tagline": "royal purple",
        "bg": "#15111f",
        "bg_deep": "#0f0b18",
        "surface": "#1e1830",
        "surface_2": "#28203f",
        "surface_3": "#33294f",
        "text": "#ece6f7",
        "muted": "#aca2c2",
        "dim": "#7f7497",
        "accent": "#a06bff",
        "accent_hi": "#c19aff",
        "accent_lo": "#8450e6",
        "accent_text": "#d0b6ff",
        "ink": "#170d2c",
        "paper": "#f5f0ff",
    },
    {
        "id": "rose",
        "name": "Rose",
        "tagline": "warm magenta",
        "bg": "#1a1118",
        "bg_deep": "#130c11",
        "surface": "#261a23",
        "surface_2": "#33232f",
        "surface_3": "#412d3b",
        "text": "#f7e9f1",
        "muted": "#c4a6b9",
        "dim": "#927587",
        "accent": "#f472b6",
        "accent_hi": "#ff9fd0",
        "accent_lo": "#d95497",
        "accent_text": "#ffb8dd",
        "ink": "#2c0d21",
        "paper": "#fff1f8",
    },
    {
        "id": "crimson",
        "name": "Crimson",
        "tagline": "bold ruby red",
        "bg": "#191112",
        "bg_deep": "#120b0c",
        "surface": "#24181a",
        "surface_2": "#302023",
        "surface_3": "#3d2a2e",
        "text": "#f5e7e8",
        "muted": "#bfa3a6",
        "dim": "#8c7073",
        "accent": "#f25f6b",
        "accent_hi": "#ff8b95",
        "accent_lo": "#d63f4c",
        "accent_text": "#ffb0b6",
        "ink": "#2b0c10",
        "paper": "#fff0f1",
    },
    {
        "id": "graphite",
        "name": "Graphite",
        "tagline": "monochrome",
        "bg": "#131518",
        "bg_deep": "#0d0f11",
        "surface": "#1b1e22",
        "surface_2": "#23272c",
        "surface_3": "#2c3137",
        "text": "#edf0f3",
        "muted": "#a3abb4",
        "dim": "#737c86",
        "accent": "#d7dde6",
        "accent_hi": "#f4f7fa",
        "accent_lo": "#a9b3bf",
        "accent_text": "#eef2f7",
        "ink": "#15181c",
        "paper": "#f6f8fa",
    },
]


def _amber_vars() -> dict[str, str]:
    """openhop's original :root palette, verbatim."""
    values = {
        "--bg": "#151619",
        "--bg-deep": "#101113",
        "--surface": "#1d1f23",
        "--surface-2": "#24262b",
        "--surface-3": "#2c2f35",
        "--line": "rgba(236, 233, 222, 0.075)",
        "--line-strong": "rgba(236, 233, 222, 0.14)",
        "--line-hard": "rgba(236, 233, 222, 0.24)",
        "--text": "#ecebe4",
        "--muted": "#a8a59b",
        "--dim": "#7a776f",
        "--amber": "#f2b318",
        "--amber-hi": "#ffc535",
        "--amber-lo": "#d99f0e",
        "--amber-text": "#f7cc5c",
        "--amber-soft": "rgba(242, 179, 24, 0.10)",
        "--amber-line": "rgba(242, 179, 24, 0.45)",
        "--ink": "#1f2125",
        "--paper": "#efede6",
        "--g-app": "radial-gradient(1400px 520px at 50% -12%, rgba(242, 179, 24, 0.05), rgba(242, 179, 24, 0) 62%), linear-gradient(180deg, #17181b 0%, #131416 100%)",
        "--g-bar": "linear-gradient(180deg, #17181b 0%, #0f1012 100%)",
        "--g-surface": "linear-gradient(180deg, #222428 0%, #1c1e22 100%)",
        "--g-raised": "linear-gradient(180deg, #2b2d32 0%, #232529 100%)",
        "--g-raised-hi": "linear-gradient(180deg, #34363c 0%, #2b2d32 100%)",
        "--g-sunken": "linear-gradient(180deg, #0e0f11 0%, #131416 100%)",
        "--g-amber": "linear-gradient(180deg, #f9c537 0%, #f2b318 52%, #e4a60f 100%)",
        "--g-amber-hi": "linear-gradient(180deg, #ffd34f 0%, #f9bf22 55%, #eeae14 100%)",
        "--g-green": "linear-gradient(180deg, #4cc988 0%, #3fb97a 55%, #34a56b 100%)",
        "--sheen": "inset 0 1px 0 rgba(255, 255, 255, 0.045)",
        "--kh-accent-rgb": "242, 179, 24",
        "--kh-stripe-dark": "#3b2f12",
        "--kh-tab-active": "#2b2a27",
        "--kh-view-active": "#33353b",
        "--kh-mode-active": "#323238",
        "--kh-card-top": "#25272c",
        "--kh-card-bot": "#1e2024",
        "--kh-pop-top": "#313339",
        "--kh-pop-bot": "#27292e",
        "--kh-toast-top": "#303238",
        "--kh-toast-bot": "#26282d",
        "--kh-modal-top": "#2c2e33",
        "--kh-modal-bot": "#222428",
    }
    values.update(_STATUS)
    return values


def _derive_vars(spec: dict, status: dict | None = None) -> dict[str, str]:
    bg, bg_deep = spec["bg"], spec["bg_deep"]
    surface, surface_2, surface_3 = spec["surface"], spec["surface_2"], spec["surface_3"]
    text = spec["text"]
    accent, accent_hi, accent_lo = spec["accent"], spec["accent_hi"], spec["accent_lo"]
    values = {
        "--bg": bg,
        "--bg-deep": bg_deep,
        "--surface": surface,
        "--surface-2": surface_2,
        "--surface-3": surface_3,
        "--line": _rgba(text, 0.075),
        "--line-strong": _rgba(text, 0.14),
        "--line-hard": _rgba(text, 0.24),
        "--text": text,
        "--muted": spec["muted"],
        "--dim": spec["dim"],
        "--amber": accent,
        "--amber-hi": accent_hi,
        "--amber-lo": accent_lo,
        "--amber-text": spec["accent_text"],
        "--amber-soft": _rgba(accent, 0.10),
        "--amber-line": _rgba(accent, 0.45),
        "--ink": spec["ink"],
        "--paper": spec["paper"],
        "--g-app": (
            f"radial-gradient(1400px 520px at 50% -12%, {_rgba(accent, 0.06)}, {_rgba(accent, 0.0)} 62%), "
            f"linear-gradient(180deg, {blend(bg, '#ffffff', 0.015)} 0%, {blend(bg, '#000000', 0.04)} 100%)"
        ),
        "--g-bar": f"linear-gradient(180deg, {blend(bg, '#ffffff', 0.015)} 0%, {blend(bg, '#000000', 0.12)} 100%)",
        "--g-surface": f"linear-gradient(180deg, {blend(surface, '#ffffff', 0.028)} 0%, {blend(surface, bg, 0.20)} 100%)",
        "--g-raised": f"linear-gradient(180deg, {blend(surface_2, '#ffffff', 0.035)} 0%, {blend(surface_2, bg, 0.18)} 100%)",
        "--g-raised-hi": f"linear-gradient(180deg, {blend(surface_3, '#ffffff', 0.04)} 0%, {blend(surface_3, surface_2, 0.40)} 100%)",
        "--g-sunken": f"linear-gradient(180deg, {blend(bg_deep, '#000000', 0.15)} 0%, {blend(bg_deep, bg, 0.55)} 100%)",
        "--g-amber": f"linear-gradient(180deg, {accent_hi} 0%, {accent} 52%, {accent_lo} 100%)",
        "--g-amber-hi": (
            f"linear-gradient(180deg, {blend(accent_hi, '#ffffff', 0.22)} 0%, "
            f"{blend(accent_hi, accent, 0.50)} 55%, {blend(accent_lo, accent, 0.35)} 100%)"
        ),
        "--g-green": "linear-gradient(180deg, #4cc988 0%, #3fb97a 55%, #34a56b 100%)",
        "--sheen": "inset 0 1px 0 rgba(255, 255, 255, 0.045)",
        "--kh-accent-rgb": _rgb_triplet(accent),
        "--kh-stripe-dark": blend(bg, accent, 0.20),
        "--kh-tab-active": blend(surface_2, text, 0.05),
        "--kh-view-active": blend(surface_3, text, 0.07),
        "--kh-mode-active": blend(surface_3, text, 0.04),
        "--kh-card-top": blend(surface_2, "#ffffff", 0.03),
        "--kh-card-bot": blend(surface_2, bg, 0.25),
        "--kh-pop-top": blend(surface_3, "#ffffff", 0.02),
        "--kh-pop-bot": blend(surface_3, bg, 0.30),
        "--kh-toast-top": blend(surface_3, "#ffffff", 0.025),
        "--kh-toast-bot": blend(surface_3, bg, 0.22),
        "--kh-modal-top": blend(surface_3, "#ffffff", 0.01),
        "--kh-modal-bot": blend(surface_2, bg, 0.30),
    }
    if spec["id"] == "liquid-glass":
        values.update(
            {
                "--g-app": (
                    "radial-gradient(1200px 640px at 18% -10%, rgba(255, 255, 255, 0.14), rgba(255, 255, 255, 0) 58%), "
                    "radial-gradient(1000px 620px at 88% 8%, rgba(255, 255, 255, 0.075), rgba(255, 255, 255, 0) 55%), "
                    "radial-gradient(1100px 700px at 55% 115%, rgba(255, 255, 255, 0.06), rgba(255, 255, 255, 0) 60%), "
                    "linear-gradient(160deg, #0c0f15 0%, #07090d 45%, #030406 100%)"
                ),
                "--g-bar": "linear-gradient(180deg, rgba(22, 25, 31, 0.72) 0%, rgba(10, 12, 16, 0.64) 100%)",
                "--g-surface": "linear-gradient(180deg, rgba(255, 255, 255, 0.12) 0%, rgba(255, 255, 255, 0.05) 100%)",
                "--g-raised": "linear-gradient(180deg, rgba(255, 255, 255, 0.16) 0%, rgba(255, 255, 255, 0.07) 100%)",
                "--g-raised-hi": "linear-gradient(180deg, rgba(255, 255, 255, 0.22) 0%, rgba(255, 255, 255, 0.11) 100%)",
                "--g-sunken": "linear-gradient(180deg, rgba(0, 0, 0, 0.32) 0%, rgba(255, 255, 255, 0.04) 100%)",
                "--g-amber": "linear-gradient(180deg, #ffffff 0%, #edf1f6 52%, #c9d1dd 100%)",
                "--g-amber-hi": "linear-gradient(180deg, #ffffff 0%, #f5f8fb 55%, #d8dee8 100%)",
                "--kh-stripe-dark": "rgba(255, 255, 255, 0.18)",
                "--kh-view-active": "rgba(255, 255, 255, 0.24)",
                "--kh-tab-active": "rgba(255, 255, 255, 0.26)",
                "--kh-mode-active": "rgba(255, 255, 255, 0.24)",
                "--sheen": "inset 0 1px 0 rgba(255, 255, 255, 0.26)",
            }
        )
    elif spec.get("mode") == "glass":
        accent2 = spec.get("accent2") or accent_hi
        values.update(
            {
                "--g-app": (
                    f"radial-gradient(1100px 640px at 16% -10%, {_rgba(accent2, 0.16)}, {_rgba(accent2, 0.0)} 58%), "
                    f"radial-gradient(1000px 620px at 88% 8%, {_rgba(accent, 0.13)}, {_rgba(accent, 0.0)} 55%), "
                    f"radial-gradient(1100px 700px at 55% 115%, {_rgba(accent2, 0.09)}, {_rgba(accent2, 0.0)} 60%), "
                    f"linear-gradient(160deg, {blend(bg, '#ffffff', 0.05)} 0%, {bg} 48%, {bg_deep} 100%)"
                ),
                "--g-bar": (
                    f"linear-gradient(180deg, {_rgba(blend(bg, '#ffffff', 0.09), 0.72)} 0%, "
                    f"{_rgba(bg_deep, 0.64)} 100%)"
                ),
                "--g-surface": "linear-gradient(180deg, rgba(255, 255, 255, 0.13) 0%, rgba(255, 255, 255, 0.055) 100%)",
                "--g-raised": "linear-gradient(180deg, rgba(255, 255, 255, 0.17) 0%, rgba(255, 255, 255, 0.075) 100%)",
                "--g-raised-hi": "linear-gradient(180deg, rgba(255, 255, 255, 0.23) 0%, rgba(255, 255, 255, 0.11) 100%)",
                "--g-sunken": "linear-gradient(180deg, rgba(0, 0, 0, 0.32) 0%, rgba(255, 255, 255, 0.04) 100%)",
                "--g-amber": f"linear-gradient(180deg, {accent_hi} 0%, {accent} 52%, {accent_lo} 100%)",
                "--g-amber-hi": (
                    f"linear-gradient(180deg, {blend(accent_hi, '#ffffff', 0.18)} 0%, "
                    f"{blend(accent_hi, accent, 0.50)} 55%, {blend(accent_lo, accent, 0.35)} 100%)"
                ),
                "--kh-view-active": "rgba(255, 255, 255, 0.22)",
                "--kh-tab-active": "rgba(255, 255, 255, 0.24)",
                "--kh-mode-active": "rgba(255, 255, 255, 0.22)",
                "--sheen": "inset 0 1px 0 rgba(255, 255, 255, 0.24)",
            }
        )
    values.update(status or _STATUS)
    return values


GLASS_CSS = """\
/* ======================================================================
   Liquid Glass — frosted blur surfaces, specular edges, monochrome depth
   ====================================================================== */
:root {
  --r: 22px;
  --r-sm: 12px;
  --glass-line: rgba(255, 255, 255, 0.15);
  --glass-line-strong: rgba(255, 255, 255, 0.24);
  --glass-hi: rgba(255, 255, 255, 0.26);
}
html { background-color: #040507; }
body {
  background: #050608 !important;
  color: var(--text);
}
/* Ambient monochrome light behind the frosted panes */
body::before {
  content: "";
  position: fixed;
  inset: 0;
  z-index: 0;
  pointer-events: none;
  background:
    radial-gradient(760px 560px at 14% 4%, rgba(255, 255, 255, 0.32), rgba(255, 255, 255, 0) 70%),
    radial-gradient(680px 520px at 88% 4%, rgba(226, 234, 248, 0.22), rgba(220, 228, 244, 0) 68%),
    radial-gradient(720px 560px at 72% 96%, rgba(255, 255, 255, 0.16), rgba(255, 255, 255, 0) 68%),
    radial-gradient(700px 520px at 4% 92%, rgba(166, 180, 200, 0.20), rgba(160, 174, 196, 0) 68%),
    radial-gradient(900px 600px at 50% 44%, rgba(210, 220, 236, 0.08), rgba(210, 220, 236, 0) 70%);
  filter: blur(10px);
  transform-origin: 50% 50%;
  animation: khGlassDrift 28s ease-in-out infinite alternate;
}
body::after {
  content: "";
  position: fixed;
  inset: 0;
  z-index: 0;
  pointer-events: none;
  background:
    radial-gradient(120% 70% at 50% 0%, rgba(255, 255, 255, 0.07), rgba(255, 255, 255, 0) 58%),
    linear-gradient(180deg, rgba(4, 6, 9, 0.04) 0%, rgba(2, 3, 5, 0.42) 100%);
}
@keyframes khGlassDrift {
  from { transform: translate3d(-1%, -0.8%, 0) scale(1.04); }
  to   { transform: translate3d(1%, 1%, 0) scale(1.10); }
}
@media (prefers-reduced-motion: reduce) { body::before { animation: none; } }

/* Title bar and footer sit above the ambient light as frosted strips */
.topbar {
  position: relative;
  z-index: 3;
  background: linear-gradient(180deg, rgba(22, 25, 32, 0.72) 0%, rgba(9, 11, 15, 0.58) 100%) !important;
  -webkit-backdrop-filter: blur(30px) saturate(150%);
  backdrop-filter: blur(30px) saturate(150%);
  border-bottom: 1px solid rgba(255, 255, 255, 0.10) !important;
  box-shadow: 0 1px 0 rgba(0, 0, 0, 0.45), 0 14px 34px -22px rgba(0, 0, 0, 0.85) !important;
}
.inspector {
  position: relative;
  z-index: 2;
  background: rgba(8, 10, 14, 0.56) !important;
  -webkit-backdrop-filter: blur(24px) saturate(140%);
  backdrop-filter: blur(24px) saturate(140%);
  border-top: 1px solid rgba(255, 255, 255, 0.10) !important;
}
.main { z-index: 1; }
.main::-webkit-scrollbar { width: 10px; }
.main::-webkit-scrollbar-track { background: transparent; }
.main::-webkit-scrollbar-thumb {
  background: rgba(255, 255, 255, 0.14);
  border: 3px solid transparent;
  border-radius: 999px;
  background-clip: padding-box;
}
.main::-webkit-scrollbar-thumb:hover { background: rgba(255, 255, 255, 0.26); background-clip: padding-box; }
.report-body::-webkit-scrollbar, .logbox::-webkit-scrollbar { width: 8px; }
.report-body::-webkit-scrollbar-thumb, .logbox::-webkit-scrollbar-thumb {
  background: rgba(255, 255, 255, 0.16);
  border-radius: 999px;
}

/* Shared frosted glass pane */
.card, .health, .tb, .tk, .action, .nb, .stat, .rk-card, .rk-join, .rk-me, .vpn-card, .updbar {
  background:
    linear-gradient(180deg, rgba(255, 255, 255, 0.165) 0%, rgba(255, 255, 255, 0.078) 46%, rgba(255, 255, 255, 0.052) 100%) !important;
  -webkit-backdrop-filter: blur(28px) saturate(150%);
  backdrop-filter: blur(28px) saturate(150%);
  border: 1px solid var(--glass-line) !important;
  border-radius: var(--r) !important;
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.32),
    inset 0 -1px 0 rgba(255, 255, 255, 0.05),
    0 18px 42px -20px rgba(0, 0, 0, 0.72),
    0 2px 8px rgba(0, 0, 0, 0.26) !important;
  clip-path: none !important;
}
.health, .tb, .tk, .nb, .action, .stat, .rk-card, .rk-join, .rk-me, .vpn-card, .updbar {
  overflow: hidden;
}
.card { padding: 14px 16px 16px; }
/* Specular hairline on top of key cards */
.health, .action.primary, .tb, .tk { position: relative; }
.health:hover, .card:hover, .tk:hover {
  border-color: rgba(255, 255, 255, 0.20) !important;
}

/* Telemetry strip becomes separate glass tiles */
.stats {
  gap: 10px !important;
  background: transparent !important;
  border: 0 !important;
  border-radius: 0 !important;
  overflow: visible !important;
  margin-top: 14px !important;
}
.stat { padding: 12px 14px 13px; }
.stat.clickable:hover {
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.20) 0%, rgba(255, 255, 255, 0.10) 100%) !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.34), 0 16px 36px -18px rgba(0, 0, 0, 0.7) !important;
}

/* Monochrome hazard bands and accent bars */
.health-band, .tk-band, .rk-band {
  background: linear-gradient(180deg, #ffffff 0%, #b6c0cf 100%) !important;
}
.health.bad .health-band {
  background: repeating-linear-gradient(-45deg, #f4f6f9 0 7px, rgba(255, 255, 255, 0.22) 7px 14px) !important;
}
.health.busy .health-band {
  background: repeating-linear-gradient(-45deg, #e8edf4 0 7px, rgba(255, 255, 255, 0.15) 7px 14px) !important;
}
.tb-band {
  background: repeating-linear-gradient(-45deg, #f4f6f9 0 7px, rgba(255, 255, 255, 0.17) 7px 14px) !important;
}
.tb.paused .tb-band {
  background: repeating-linear-gradient(-45deg, #b9c1cd 0 7px, rgba(255, 255, 255, 0.12) 7px 14px) !important;
}
.tb.off .tb-band { background: rgba(255, 255, 255, 0.15) !important; }
.stripes-band {
  background: repeating-linear-gradient(-45deg, #f4f6f9 0 16px, rgba(255, 255, 255, 0.18) 16px 32px) !important;
}
.nb.stripes::before {
  background: repeating-linear-gradient(-45deg, #f4f6f9 0 8px, rgba(255, 255, 255, 0.2) 8px 16px) !important;
}

/* Primary action: bright frosted white glass with dark ink */
.action.primary, .btn-solid {
  background: var(--g-amber) !important;
  border-color: rgba(255, 255, 255, 0.55) !important;
  color: var(--ink) !important;
  clip-path: none !important;
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.9),
    inset 0 -1px 0 rgba(0, 0, 0, 0.12),
    0 10px 26px -10px rgba(255, 255, 255, 0.28),
    0 4px 12px rgba(0, 0, 0, 0.35) !important;
}
.action.primary:hover:not(:disabled), .btn-solid:hover:not(:disabled) {
  background: var(--g-amber-hi) !important;
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.95),
    0 14px 32px -10px rgba(255, 255, 255, 0.34),
    0 4px 12px rgba(0, 0, 0, 0.35) !important;
}
.action.primary[data-icon]::before, .btn-solid[data-icon]::before {
  background: var(--ink) !important;
  color: var(--ink) !important;
}
.action.primary .action-sub { color: rgba(10, 12, 16, 0.68) !important; }
.action.primary .lbl { color: var(--ink) !important; }

/* Secondary glass buttons */
.btn {
  border-radius: 10px !important;
  background: rgba(255, 255, 255, 0.075) !important;
  border: 1px solid rgba(255, 255, 255, 0.14) !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.18), 0 2px 5px rgba(0, 0, 0, 0.22) !important;
  color: var(--text);
}
.btn:hover:not(:disabled) {
  background: rgba(255, 255, 255, 0.13) !important;
  border-color: rgba(255, 255, 255, 0.24) !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.24), 0 4px 10px rgba(0, 0, 0, 0.28) !important;
}
.btn:active:not(:disabled) {
  background: rgba(255, 255, 255, 0.16) !important;
  transform: translateY(1px) scale(0.985);
}
.btn-primary {
  background: rgba(255, 255, 255, 0.17) !important;
  border-color: rgba(255, 255, 255, 0.34) !important;
  color: #ffffff !important;
}
.btn-primary:hover:not(:disabled) {
  background: rgba(255, 255, 255, 0.25) !important;
  border-color: rgba(255, 255, 255, 0.48) !important;
}
.btn-ghost {
  background: transparent !important;
  border-color: transparent !important;
  box-shadow: none !important;
  color: var(--muted) !important;
}
.btn-ghost:hover:not(:disabled) {
  background: rgba(255, 255, 255, 0.09) !important;
  border-color: rgba(255, 255, 255, 0.12) !important;
  box-shadow: none !important;
  color: var(--text) !important;
}
.btn-danger {
  background: rgba(255, 255, 255, 0.09) !important;
  border-color: rgba(255, 255, 255, 0.2) !important;
  color: #e3e8ef !important;
}
.btn-danger:hover:not(:disabled) { background: rgba(255, 255, 255, 0.16) !important; border-color: rgba(255, 255, 255, 0.3) !important; }
.btn-danger.filled {
  background: linear-gradient(180deg, #ffffff 0%, #cbd2dd 100%) !important;
  border-color: rgba(255, 255, 255, 0.5) !important;
  color: var(--ink) !important;
}

/* Segmented controls: glass pills */
.view-switch, .rk-seg {
  background: rgba(255, 255, 255, 0.055) !important;
  border: 1px solid rgba(255, 255, 255, 0.12) !important;
  border-radius: 13px !important;
  padding: 3px !important;
  -webkit-backdrop-filter: blur(16px);
  backdrop-filter: blur(16px);
}
.view-switch button, .rk-seg button { border-radius: 9px !important; }
.mode-tabs {
  background: rgba(255, 255, 255, 0.05) !important;
  border: 1px solid rgba(255, 255, 255, 0.11) !important;
  border-radius: 15px !important;
  padding: 3px !important;
  gap: 3px !important;
  -webkit-backdrop-filter: blur(16px);
  backdrop-filter: blur(16px);
}
.mode-tab { border-radius: 10px !important; }
.tabs > .glider, .tab.active,
.mode-tabs > .glider, .mode-tab.active,
.view-switch button.active, .rk-seg button.active, .glider {
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.27) 0%, rgba(255, 255, 255, 0.15) 100%) !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.36), 0 2px 7px rgba(0, 0, 0, 0.32) !important;
  color: #ffffff !important;
  border-radius: 9px !important;
}
.tab.active, .mode-tab.active { border-radius: 10px !important; color: #ffffff !important; }
.mode-tab.active::before { background-color: #ffffff !important; }
.tab:hover:not(.active), .mode-tab:hover:not(.active), .view-switch button:hover:not(.active), .rk-seg button:hover:not(.active) {
  background: rgba(255, 255, 255, 0.07) !important;
  color: var(--text) !important;
  border-radius: 9px !important;
}
.mode-tab.active:hover { background: linear-gradient(180deg, rgba(255, 255, 255, 0.29) 0%, rgba(255, 255, 255, 0.17) 100%) !important; }

/* Inputs and selects */
.input-sm, .select-sm, select.edge-select, textarea.report-text {
  background: rgba(255, 255, 255, 0.065) !important;
  border: 1px solid rgba(255, 255, 255, 0.14) !important;
  border-radius: 11px !important;
  color: var(--text) !important;
  box-shadow: inset 0 1px 2px rgba(0, 0, 0, 0.30), inset 0 1px 0 rgba(255, 255, 255, 0.06) !important;
}
.input-sm:hover, .select-sm:hover, select.edge-select:hover, textarea.report-text:hover {
  border-color: rgba(255, 255, 255, 0.24) !important;
  background: rgba(255, 255, 255, 0.085) !important;
}
.input-sm:focus, .select-sm:focus, select.edge-select:focus, textarea.report-text:focus {
  border-color: rgba(255, 255, 255, 0.42) !important;
  box-shadow: 0 0 0 3px rgba(255, 255, 255, 0.11), inset 0 1px 2px rgba(0, 0, 0, 0.24) !important;
  outline: none;
}
select option { background: #14171d !important; color: var(--text) !important; }
.input-sm::placeholder, textarea.report-text::placeholder { color: var(--dim) !important; }

/* Hardware toggles: monochrome glass pill */
.switch .slider {
  background: rgba(255, 255, 255, 0.075) !important;
  border-color: rgba(255, 255, 255, 0.22) !important;
  border-radius: 999px !important;
}
.switch .slider::after {
  background: linear-gradient(180deg, #ffffff 0%, #c7d0dc 100%) !important;
  border-radius: 999px !important;
}
.switch .slider::before {
  background: #aab3c0 !important;
  background-image: none !important;
  border-radius: 999px !important;
}
.switch input:checked + .slider { border-color: rgba(255, 255, 255, 0.46) !important; }
.switch input:checked + .slider::before {
  background: #0b0d11 !important;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.45) !important;
}
.switch input:focus-visible + .slider { outline-color: rgba(255, 255, 255, 0.6) !important; }

/* Status pill and dots */
.status-pill {
  background: rgba(255, 255, 255, 0.075) !important;
  border: 1px solid rgba(255, 255, 255, 0.15) !important;
  border-radius: 999px !important;
  -webkit-backdrop-filter: blur(18px) saturate(140%);
  backdrop-filter: blur(18px) saturate(140%);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.18), 0 2px 6px rgba(0, 0, 0, 0.25);
  color: var(--muted) !important;
}
.status-pill:has(.dot.ok) {
  background: rgba(255, 255, 255, 0.16) !important;
  border-color: rgba(255, 255, 255, 0.32) !important;
  color: #ffffff !important;
}
.status-pill:has(.dot.warn) {
  background: rgba(255, 255, 255, 0.10) !important;
  border-color: rgba(255, 255, 255, 0.22) !important;
  color: #e2e7ee !important;
}
.status-pill:has(.dot.bad) {
  background: rgba(255, 255, 255, 0.07) !important;
  border-color: rgba(255, 255, 255, 0.18) !important;
  color: #cbd2dd !important;
}
.status-pill:has(.dot.spin) {
  background: rgba(255, 255, 255, 0.12) !important;
  border-color: rgba(255, 255, 255, 0.25) !important;
  color: #edf1f6 !important;
}
.dot.ok { box-shadow: 0 0 0 3px rgba(255, 255, 255, 0.18) !important; }
.dot.warn { box-shadow: 0 0 0 3px rgba(255, 255, 255, 0.14) !important; }
.dot.bad { box-shadow: 0 0 0 3px rgba(255, 255, 255, 0.10) !important; }
.dot.spin { box-shadow: 0 0 0 3px rgba(255, 255, 255, 0.16) !important; }
.tag { border-radius: 999px !important; letter-spacing: 0.4px; }
.tag.ok { color: #ffffff !important; border-color: rgba(255, 255, 255, 0.34) !important; background: rgba(255, 255, 255, 0.13) !important; }
.tag.warn { color: #e4e9f0 !important; border-color: rgba(255, 255, 255, 0.24) !important; background: rgba(255, 255, 255, 0.085) !important; }
.tag.bad { color: #d3dae4 !important; border-color: rgba(255, 255, 255, 0.22) !important; background: rgba(255, 255, 255, 0.07) !important; }

/* Modals, notices, menus, toasts and tooltips are denser frosted glass */
.modal-backdrop {
  background: rgba(2, 3, 5, 0.55) !important;
  -webkit-backdrop-filter: blur(9px);
  backdrop-filter: blur(9px);
}
.modal {
  background: linear-gradient(180deg, rgba(38, 42, 50, 0.82) 0%, rgba(17, 19, 25, 0.90) 100%) !important;
  -webkit-backdrop-filter: blur(38px) saturate(160%);
  backdrop-filter: blur(38px) saturate(160%);
  border: 1px solid rgba(255, 255, 255, 0.16) !important;
  border-top: 1px solid rgba(255, 255, 255, 0.24) !important;
  border-radius: 22px !important;
  box-shadow: 0 32px 80px rgba(0, 0, 0, 0.66), inset 0 1px 0 rgba(255, 255, 255, 0.24) !important;
}
.modal.danger, .modal.notice-modal, .modal.notice-modal.ad { border-top-color: rgba(255, 255, 255, 0.24) !important; }
.modal.notice-modal.stripes { padding-top: 0; overflow: hidden; }
.toast {
  background: linear-gradient(180deg, rgba(36, 40, 48, 0.86) 0%, rgba(15, 17, 23, 0.92) 100%) !important;
  -webkit-backdrop-filter: blur(28px) saturate(160%);
  backdrop-filter: blur(28px) saturate(160%);
  border: 1px solid rgba(255, 255, 255, 0.16) !important;
  border-left: 3px solid rgba(255, 255, 255, 0.45) !important;
  border-radius: 16px !important;
  box-shadow: 0 20px 46px rgba(0, 0, 0, 0.52), inset 0 1px 0 rgba(255, 255, 255, 0.22) !important;
  color: var(--text) !important;
}
.toast.error, .toast.success {
  background: linear-gradient(180deg, rgba(36, 40, 48, 0.86) 0%, rgba(15, 17, 23, 0.92) 100%) !important;
  border-left-color: rgba(255, 255, 255, 0.5) !important;
}
.float-tip {
  background: linear-gradient(180deg, rgba(32, 36, 44, 0.88) 0%, rgba(12, 14, 19, 0.93) 100%) !important;
  -webkit-backdrop-filter: blur(28px) saturate(160%);
  backdrop-filter: blur(28px) saturate(160%);
  border: 1px solid rgba(255, 255, 255, 0.16) !important;
  border-radius: 16px !important;
  box-shadow: 0 22px 54px rgba(0, 0, 0, 0.56), inset 0 1px 0 rgba(255, 255, 255, 0.20) !important;
}
.float-tip-arrow { background: #1b1f26 !important; border-color: rgba(255, 255, 255, 0.16) !important; }
.float-tip.above .float-tip-arrow { background: #0f1116 !important; }

/* Ranking bits */
.rk-row.mine {
  background: rgba(255, 255, 255, 0.09) !important;
  box-shadow: inset 3px 0 0 #ffffff !important;
  border-radius: 10px;
}
.rk-row.mine .who { color: #ffffff !important; }
.rk-row.top1 .pos { color: #ffffff !important; }
.rk-row.top2 .pos { color: #d6dce5 !important; }
.rk-row.top3 .pos { color: #aab3c0 !important; }
.rk-linkbox { border-color: rgba(255, 255, 255, 0.28) !important; border-radius: 14px !important; }
.rk-code { color: #ffffff !important; }
.rk-join, .rk-me { background: linear-gradient(120deg, rgba(255, 255, 255, 0.15), rgba(255, 255, 255, 0.05)) !important; }
.vpn-card.active {
  box-shadow: inset 3px 0 0 #ffffff, inset 0 0 0 99px rgba(255, 255, 255, 0.06),
    inset 0 1px 0 var(--glass-hi), 0 18px 42px -20px rgba(0, 0, 0, 0.72) !important;
}
.vpn-form, .report-preview, .tb-intro, .wg-item, .report-file-list li, .notice-box {
  background: rgba(255, 255, 255, 0.05) !important;
  border-color: rgba(255, 255, 255, 0.12) !important;
  border-radius: 12px !important;
}
.wg-steps li::before { border-radius: 8px !important; border-color: rgba(255, 255, 255, 0.26) !important; color: #ffffff !important; }
.updbar { border-left: 3px solid rgba(255, 255, 255, 0.42) !important; }

/* Focus rings and selection stay monochrome */
:focus-visible { outline: 2px solid rgba(255, 255, 255, 0.55); outline-offset: 2px; }
::selection { background: rgba(255, 255, 255, 0.28) !important; color: #ffffff !important; }

/* Fallback when the WebView can't blur: denser panes keep text readable */
@supports not ((backdrop-filter: blur(1px)) or (-webkit-backdrop-filter: blur(1px))) {
  .card, .health, .tb, .tk, .action, .nb, .stat, .rk-card, .rk-join, .rk-me, .vpn-card, .updbar {
    background: linear-gradient(180deg, rgba(34, 38, 46, 0.95), rgba(18, 20, 26, 0.95)) !important;
  }
  .topbar, .inspector { background: #0c0f14 !important; }
}
"""


BRIDGE_CSS = """\
/* kevin-hop theme bridges: map openhop's hard-coded amber/surface tints onto theme tokens */
::selection { background: rgba(var(--kh-accent-rgb), 0.32); color: var(--paper); }
.brand .logo path:first-child { fill: var(--amber); }
.brand .logo rect { fill: var(--ink); }
.brand .logo path:not(:first-child) { fill: none; stroke: var(--ink); }
.tk { background: linear-gradient(180deg, rgba(255, 255, 255, 0.03), rgba(255, 255, 255, 0) 45%), linear-gradient(100deg, rgba(var(--kh-accent-rgb), 0.07), rgba(0, 0, 0, 0) 52%), var(--g-surface); }
@keyframes khUpdFlash {
  0%, 100% { box-shadow: 0 0 0 0 rgba(var(--kh-accent-rgb), 0); }
  50% { box-shadow: 0 0 0 3px rgba(var(--kh-accent-rgb), 0.85); }
}
.updbar.flash, .updbar.flash #btnApplyUpdate { animation: khUpdFlash 0.7s ease-in-out 3; }
@media (prefers-reduced-motion: reduce) {
  .updbar.flash, .updbar.flash #btnApplyUpdate { animation: none; box-shadow: 0 0 0 3px rgba(var(--kh-accent-rgb), 0.85); }
}
.btn-primary { background: linear-gradient(180deg, rgba(var(--kh-accent-rgb), 0.17), rgba(var(--kh-accent-rgb), 0.06)); border-color: var(--amber-line); color: var(--amber-text); }
.btn-primary:hover:not(:disabled) { border-color: var(--amber); box-shadow: inset 0 0 0 99px rgba(var(--kh-accent-rgb), 0.08); }
.glider { background-color: var(--kh-view-active); }
.view-switch button.active, .rk-seg button.active { background-color: var(--kh-view-active); }
.tabs > .glider, .tab.active { background-color: var(--kh-tab-active); }
.mode-tabs > .glider, .mode-tab.active { background-color: var(--kh-mode-active); }
.vpn-card, .stat { background: linear-gradient(180deg, var(--kh-card-top) 0%, var(--kh-card-bot) 100%); }
.vpn-card.active { box-shadow: inset 2px 0 0 var(--amber), inset 0 0 0 99px rgba(var(--kh-accent-rgb), 0.035); }
.float-tip { background: linear-gradient(180deg, var(--kh-pop-top) 0%, var(--kh-pop-bot) 100%); }
.float-tip.above .float-tip-arrow { background: var(--kh-pop-bot); }
.toast { background: linear-gradient(180deg, var(--kh-toast-top) 0%, var(--kh-toast-bot) 100%); }
.toast.error, .toast.success { background: linear-gradient(180deg, var(--kh-toast-top) 0%, var(--kh-toast-bot) 100%); }
.modal { background: linear-gradient(180deg, var(--kh-modal-top) 0%, var(--kh-modal-bot) 100%); }
.tb { background: linear-gradient(180deg, rgba(255, 255, 255, 0.03), rgba(255, 255, 255, 0) 45%), linear-gradient(100deg, rgba(var(--kh-accent-rgb), 0.10), rgba(0, 0, 0, 0) 48%), var(--g-surface); }
.tb-band { background: repeating-linear-gradient(-45deg, var(--amber) 0 7px, var(--kh-stripe-dark) 7px 14px); }
.tb.off .tb-band { background: var(--line-hard); }
.rk-join, .rk-me { background: linear-gradient(100deg, rgba(var(--kh-accent-rgb), 0.08), rgba(0, 0, 0, 0) 55%), var(--g-surface); }
.stripes-band { background: repeating-linear-gradient(-45deg, var(--amber) 0 16px, var(--ink) 16px 32px); }
.nb.stripes::before { background: repeating-linear-gradient(-45deg, var(--amber) 0 8px, var(--ink) 8px 16px); }
select.edge-select:focus, .input-sm:focus, .select-sm:focus { border-color: var(--amber); box-shadow: 0 0 0 3px rgba(var(--kh-accent-rgb), 0.14); }
"""


def _glass_tint_css(spec: dict) -> str:
    """Tinted frosted glass layer for custom styles (appended after GLASS_CSS)."""
    accent = spec["accent"]
    accent2 = spec.get("accent2") or spec["accent_hi"]
    bg = spec["bg"]
    bg_deep = spec["bg_deep"]
    ink = spec["ink"]
    accent_hi = spec["accent_hi"]
    accent_lo = spec["accent_lo"]
    sub = _rgba(ink, 0.68)
    return f"""\
/* ======================================================================
   Custom frosted glass tint
   ====================================================================== */
html {{ background-color: {bg_deep}; }}
body {{ background: {bg} !important; }}
body::before {{
  background:
    radial-gradient(760px 560px at 14% 4%, {_rgba(accent, 0.42)}, {_rgba(accent, 0.0)} 70%),
    radial-gradient(680px 520px at 88% 4%, {_rgba(accent2, 0.34)}, {_rgba(accent2, 0.0)} 68%),
    radial-gradient(720px 560px at 72% 96%, {_rgba(accent2, 0.20)}, {_rgba(accent2, 0.0)} 68%),
    radial-gradient(700px 520px at 4% 92%, {_rgba(accent, 0.26)}, {_rgba(accent, 0.0)} 68%),
    radial-gradient(900px 600px at 50% 44%, rgba(255, 255, 255, 0.06), rgba(255, 255, 255, 0) 70%);
}}
body::after {{
  background:
    radial-gradient(120% 70% at 50% 0%, rgba(255, 255, 255, 0.07), rgba(255, 255, 255, 0) 58%),
    linear-gradient(180deg, {_rgba(bg, 0.06)} 0%, {_rgba(bg_deep, 0.52)} 100%);
}}
.topbar {{
  background: linear-gradient(180deg, {_rgba(blend(bg, '#ffffff', 0.10), 0.76)} 0%, {_rgba(bg_deep, 0.66)} 100%) !important;
}}
.inspector {{ background: {_rgba(bg_deep, 0.62)} !important; }}
.card, .health, .tb, .tk, .action, .nb, .stat, .rk-card, .rk-join, .rk-me, .vpn-card, .updbar {{
  background:
    linear-gradient(180deg, rgba(255, 255, 255, 0.16) 0%, rgba(255, 255, 255, 0.07) 46%, {_rgba(accent, 0.06)} 100%) !important;
  border-color: {_rgba(accent2, 0.22)} !important;
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.30),
    inset 0 -1px 0 rgba(255, 255, 255, 0.05),
    0 18px 42px -20px rgba(0, 0, 0, 0.72),
    0 2px 8px rgba(0, 0, 0, 0.26) !important;
}}
.health:hover, .card:hover, .tk:hover {{ border-color: {_rgba(accent2, 0.38)} !important; }}
.view-switch button.active, .rk-seg button.active, .tab.active, .mode-tab.active,
.tabs > .glider, .mode-tabs > .glider {{
  background: linear-gradient(180deg, {_rgba(accent2, 0.40)} 0%, {_rgba(accent, 0.30)} 100%) !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.34), 0 2px 7px rgba(0, 0, 0, 0.32) !important;
  color: #ffffff !important;
}}
.action.primary, .btn-solid {{
  background: linear-gradient(180deg, {accent_hi} 0%, {accent} 52%, {accent_lo} 100%) !important;
  border-color: {_rgba(accent2, 0.55)} !important;
  color: {ink} !important;
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.72),
    inset 0 -1px 0 rgba(0, 0, 0, 0.14),
    0 10px 26px -10px {_rgba(accent, 0.55)},
    0 4px 12px rgba(0, 0, 0, 0.35) !important;
}}
.action.primary:hover:not(:disabled), .btn-solid:hover:not(:disabled) {{
  background: linear-gradient(180deg, {blend(accent_hi, '#ffffff', 0.18)} 0%, {blend(accent, accent_hi, 0.40)} 55%, {blend(accent_lo, accent, 0.30)} 100%) !important;
}}
.action.primary .action-sub {{ color: {sub} !important; }}
.action.primary .lbl {{ color: {ink} !important; }}
.action.primary[data-icon]::before, .btn-solid[data-icon]::before {{
  background: {ink} !important;
  color: {ink} !important;
}}
.health-band, .tk-band, .rk-band {{
  background: linear-gradient(180deg, {accent_hi} 0%, {accent} 100%) !important;
}}
.tb-band {{
  background: repeating-linear-gradient(-45deg, {accent} 0 7px, {_rgba(bg_deep, 0.85)} 7px 14px) !important;
}}
.stripes-band {{
  background: repeating-linear-gradient(-45deg, {accent} 0 16px, {_rgba(bg_deep, 0.9)} 16px 32px) !important;
}}
.nb.stripes::before {{
  background: repeating-linear-gradient(-45deg, {accent} 0 8px, {_rgba(bg_deep, 0.9)} 8px 16px) !important;
}}
.status-pill:has(.dot.ok) {{
  border-color: {_rgba(accent2, 0.55)} !important;
  background: {_rgba(accent, 0.18)} !important;
}}
.input-sm:focus, .select-sm:focus, select.edge-select:focus, textarea.report-text:focus {{
  border-color: {_rgba(accent2, 0.65)} !important;
  box-shadow: 0 0 0 3px {_rgba(accent, 0.16)}, inset 0 1px 2px rgba(0, 0, 0, 0.24) !important;
}}
.rk-row.mine {{
  background: {_rgba(accent, 0.14)} !important;
  box-shadow: inset 3px 0 0 {accent2} !important;
}}
.vpn-card.active {{
  box-shadow: inset 3px 0 0 {accent2}, inset 0 0 0 99px {_rgba(accent, 0.07)},
    inset 0 1px 0 var(--glass-hi), 0 18px 42px -20px rgba(0, 0, 0, 0.72) !important;
}}
::selection {{ background: {_rgba(accent2, 0.34)} !important; color: #ffffff !important; }}
"""


def _meta(t: dict) -> dict:
    out = {
        "id": t["id"],
        "name": t["name"],
        "tagline": t["tagline"],
        "swatch": {"bg": t["bg"], "surface": t["surface_2"], "accent": t["accent"]},
        "custom": bool(t.get("custom")),
        "mode": t.get("mode") or ("glass" if t["id"] == "liquid-glass" else "solid"),
    }
    if t.get("custom"):
        out["colors"] = dict(t.get("colors") or {})
    return out


def _build_themes() -> dict[str, dict]:
    out: dict[str, dict] = {}
    for spec in _SPECS:
        tid = spec["id"]
        if tid == "amber":
            values = _amber_vars()
        elif tid == "liquid-glass":
            values = _derive_vars(spec, _GLASS_STATUS)
        else:
            values = _derive_vars(spec)
        out[tid] = {
            "id": tid,
            "name": spec["name"],
            "tagline": spec["tagline"],
            "bg": spec["bg"],
            "surface_2": spec["surface_2"],
            "accent": spec["accent"],
            "c1": spec["accent"],
            "c2": spec["accent_hi"],
            "vars": values,
            "custom": False,
            "mode": "glass" if tid == "liquid-glass" else "solid",
        }
    return out


THEMES: dict[str, dict] = _build_themes()
ORDER: list[str] = [spec["id"] for spec in _SPECS]
CUSTOM_THEMES: dict[str, dict] = {}
CUSTOM_ORDER: list[str] = []


def normalize_hex(value: object, fallback: str = "") -> str:
    m = _HEX_RE.match(str(value or "").strip())
    if not m:
        return fallback
    h = m.group(1).lower()
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return "#" + h


def _dark_base(value: object) -> str:
    base = normalize_hex(value, DEFAULT_CUSTOM["bg"])
    guard = 0
    while luminance(base) > 0.20 and guard < 16:
        base = blend(base, "#000000", 0.24)
        guard += 1
    return base


def _clean_name(name: object) -> str:
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(name or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:28] or "My Style"


def _slug(text: str) -> str:
    low = str(text or "").lower()
    for src, dst in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        low = low.replace(src, dst)
    norm = unicodedata.normalize("NFKD", low)
    ascii_text = "".join(c for c in norm if not unicodedata.combining(c))
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text).strip("-")
    return slug[:18] or "style"


def _custom_spec(record: dict) -> dict:
    accent = normalize_hex(record.get("accent"), DEFAULT_CUSTOM["accent"])
    accent2 = normalize_hex(record.get("accent2"), DEFAULT_CUSTOM["accent2"])
    bg = _dark_base(record.get("bg"))
    mode = "solid" if str(record.get("mode") or "").lower() == "solid" else "glass"
    bg_deep = blend(bg, "#000000", 0.38)
    surface = blend(bg, "#ffffff", 0.065)
    surface_2 = blend(bg, "#ffffff", 0.115)
    surface_3 = blend(bg, "#ffffff", 0.185)
    text = blend(bg, "#ffffff", 0.93)
    muted = blend(text, bg, 0.36)
    dim = blend(text, bg, 0.56)
    accent_hi = blend(accent2, "#ffffff", 0.10)
    accent_lo = blend(accent, "#000000", 0.20)
    accent_text = blend(accent, "#ffffff", 0.45) if luminance(accent) < 0.60 else blend(accent, "#000000", 0.30)
    ink = readable_on(accent).lower()
    paper = blend(bg, "#ffffff", 0.94)
    return {
        "id": str(record.get("id") or "custom-preview"),
        "name": _clean_name(record.get("name")),
        "tagline": "custom frosted glass" if mode == "glass" else "custom solid palette",
        "bg": bg,
        "bg_deep": bg_deep,
        "surface": surface,
        "surface_2": surface_2,
        "surface_3": surface_3,
        "text": text,
        "muted": muted,
        "dim": dim,
        "accent": accent,
        "accent_hi": accent_hi,
        "accent_lo": accent_lo,
        "accent_text": accent_text,
        "ink": ink,
        "paper": paper,
        "accent2": accent2,
        "mode": mode,
        "custom": True,
    }


def _custom_entry(record: dict) -> dict:
    spec = _custom_spec(record)
    values = _derive_vars(spec)
    return {
        "id": spec["id"],
        "name": spec["name"],
        "tagline": spec["tagline"],
        "bg": spec["bg"],
        "surface_2": spec["surface_2"],
        "accent": spec["accent"],
        "c1": spec["accent"],
        "c2": spec["accent_hi"],
        "vars": values,
        "custom": True,
        "mode": spec["mode"],
        "spec": spec,
        "colors": {
            "accent": normalize_hex(record.get("accent"), DEFAULT_CUSTOM["accent"]),
            "accent2": normalize_hex(record.get("accent2"), DEFAULT_CUSTOM["accent2"]),
            "bg": normalize_hex(record.get("bg"), DEFAULT_CUSTOM["bg"]),
        },
        "record": record,
    }


def _sanitize_record(rec: object) -> dict | None:
    if not isinstance(rec, dict):
        return None
    rid = str(rec.get("id") or "").strip().lower()
    if not CUSTOM_ID_RE.match(rid) or rid in THEMES:
        return None
    accent = normalize_hex(rec.get("accent"), "")
    accent2 = normalize_hex(rec.get("accent2"), "")
    bg = normalize_hex(rec.get("bg"), "")
    if not accent or not accent2 or not bg:
        return None
    now = time.time()
    try:
        created = float(rec.get("created") or 0) or now
    except (TypeError, ValueError):
        created = now
    try:
        modified = float(rec.get("modified") or 0) or created
    except (TypeError, ValueError):
        modified = created
    return {
        "id": rid,
        "name": _clean_name(rec.get("name")),
        "accent": accent,
        "accent2": accent2,
        "bg": bg,
        "mode": "solid" if str(rec.get("mode") or "").lower() == "solid" else "glass",
        "created": created,
        "modified": modified,
    }


def set_custom(records: object) -> list[dict]:
    """Replace the in-memory custom style registry from persisted records."""
    global CUSTOM_THEMES, CUSTOM_ORDER
    clean: list[dict] = []
    seen: set[str] = set()
    if isinstance(records, (list, tuple)):
        for raw in records:
            rec = _sanitize_record(raw)
            if not rec or rec["id"] in seen:
                continue
            seen.add(rec["id"])
            clean.append(rec)
            if len(clean) >= MAX_CUSTOM:
                break
    built: dict[str, dict] = {}
    order: list[str] = []
    for rec in clean:
        built[rec["id"]] = _custom_entry(rec)
        order.append(rec["id"])
    CUSTOM_THEMES = built
    CUSTOM_ORDER = order
    return [dict(r) for r in clean]


def custom_records() -> list[dict]:
    return [dict(CUSTOM_THEMES[tid]["record"]) for tid in CUSTOM_ORDER if tid in CUSTOM_THEMES]


def save_custom(name: object, accent: object, accent2: object, bg: object,
                mode: object = "glass", style_id: object = "") -> tuple[dict | None, str]:
    clean_name = _clean_name(name)
    a1 = normalize_hex(accent, "")
    a2 = normalize_hex(accent2, "")
    base = normalize_hex(bg, "")
    if not a1 or not a2:
        return None, "Pick valid accent colours."
    if not base:
        return None, "Pick a valid background colour."
    mode_s = "solid" if str(mode or "").lower() == "solid" else "glass"
    records = custom_records()
    sid = str(style_id or "").strip().lower()
    idx = next((i for i, r in enumerate(records) if r["id"] == sid), -1) if sid else -1
    if idx < 0 and len(records) >= MAX_CUSTOM:
        return None, f"You can keep up to {MAX_CUSTOM} custom styles. Delete one first."
    now = time.time()
    if idx >= 0:
        rec = {
            "id": records[idx]["id"],
            "name": clean_name,
            "accent": a1,
            "accent2": a2,
            "bg": base,
            "mode": mode_s,
            "created": float(records[idx].get("created", now) or now),
            "modified": now,
        }
        records[idx] = rec
    else:
        taken = {r["id"] for r in records} | set(THEMES)
        root = ("custom-" + _slug(clean_name))[:48].rstrip("-")
        cand = root
        n = 2
        while cand in taken:
            suffix = f"-{n}"
            cand = root[: 48 - len(suffix)].rstrip("-") + suffix
            n += 1
        rec = {
            "id": cand,
            "name": clean_name,
            "accent": a1,
            "accent2": a2,
            "bg": base,
            "mode": mode_s,
            "created": now,
            "modified": now,
        }
        records.append(rec)
    set_custom(records)
    entry = CUSTOM_THEMES.get(rec["id"])
    if not entry:
        return None, "Could not save style."
    return dict(entry["record"]), ""


def delete_custom(style_id: object) -> bool:
    sid = str(style_id or "").strip().lower()
    records = custom_records()
    kept = [r for r in records if r["id"] != sid]
    if len(kept) == len(records):
        return False
    set_custom(kept)
    return True


def normalize(theme_id: object) -> str:
    tid = str(theme_id or "").strip().lower()
    if tid in THEMES or tid in CUSTOM_THEMES:
        return tid
    return DEFAULT_ID


def get(theme_id: object) -> dict:
    tid = normalize(theme_id)
    if tid in THEMES:
        return THEMES[tid]
    return CUSTOM_THEMES[tid]


def preset_meta() -> list[dict]:
    return [_meta(THEMES[tid]) for tid in ORDER]


def custom_meta() -> list[dict]:
    return [_meta(CUSTOM_THEMES[tid]) for tid in CUSTOM_ORDER if tid in CUSTOM_THEMES]


def list_meta() -> list[dict]:
    return preset_meta() + custom_meta()


def _css_from_vars(values: dict[str, str], spec: dict) -> str:
    lines = [":root {"]
    for key, value in values.items():
        lines.append(f"  {key}: {value};")
    lines.append("}")
    css = "\n".join(lines) + "\n\n" + BRIDGE_CSS
    tid = spec.get("id")
    is_glass = tid == "liquid-glass" or bool(spec.get("custom") and spec.get("mode") == "glass")
    if is_glass:
        css += "\n" + GLASS_CSS
        if tid != "liquid-glass":
            css += "\n" + _glass_tint_css(spec)
    return css


def preview_style(accent: object, accent2: object, bg: object, mode: object = "glass") -> dict:
    a1 = normalize_hex(accent, "")
    a2 = normalize_hex(accent2, "")
    base = normalize_hex(bg, "")
    if not a1 or not a2 or not base:
        return {"ok": False, "message": "Pick valid colours.", "css": "", "meta": {}}
    mode_s = "solid" if str(mode or "").lower() == "solid" else "glass"
    rec = {"id": "custom-preview", "name": "Preview", "accent": a1, "accent2": a2, "bg": base, "mode": mode_s}
    spec = _custom_spec(rec)
    values = _derive_vars(spec)
    meta = {
        "id": "custom-preview",
        "name": "Preview",
        "tagline": spec["tagline"],
        "swatch": {"bg": spec["bg"], "surface": spec["surface_2"], "accent": spec["accent"]},
        "custom": True,
        "mode": mode_s,
        "colors": {"accent": a1, "accent2": a2, "bg": base},
    }
    return {"ok": True, "css": _css_from_vars(values, spec), "meta": meta, "message": ""}


def css_for(theme_id: object) -> str:
    t = get(theme_id)
    if t.get("custom"):
        return _css_from_vars(t["vars"], t["spec"])
    return _css_from_vars(t["vars"], {"id": t["id"], "mode": t.get("mode")})
