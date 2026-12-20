"""Drawing kit: glass panels, gradient buttons, toggles, meters, a spinning solid.

Everything is canvas polygons. No ttk, no images, no alpha channel: glass is
built from layered fills, a 1px inner highlight and an outer glow that fades
into the background.
"""

from __future__ import annotations

import math

from .theme import Theme, blend, hexof, rgb

# ---------------------------------------------------------------------------
# geometry
# ---------------------------------------------------------------------------

PHI = (1 + 5 ** 0.5) / 2
_ARC_STEPS = 5
_VERTS = [
    (-1, PHI, 0), (1, PHI, 0), (-1, -PHI, 0), (1, -PHI, 0),
    (0, -1, PHI), (0, 1, PHI), (0, -1, -PHI), (0, 1, -PHI),
    (PHI, 0, -1), (PHI, 0, 1), (-PHI, 0, -1), (-PHI, 0, 1),
]


def _dist(a, b) -> float:
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))


_EDGES = [
    (i, j) for i in range(12) for j in range(i + 1, 12)
    if abs(_dist(_VERTS[i], _VERTS[j]) - 2.0) < 1e-6
]
_EDGE_SET = {tuple(sorted(e)) for e in _EDGES}
_FACES = [
    (i, j, k)
    for i in range(12) for j in range(i + 1, 12) for k in range(j + 1, 12)
    if (i, j) in _EDGE_SET and (j, k) in _EDGE_SET and (i, k) in _EDGE_SET
]


def _rotate(p, ax: float, ay: float):
    x, y, z = p
    cy, sy = math.cos(ay), math.sin(ay)
    x, z = x * cy - z * sy, x * sy + z * cy
    cx, sx = math.cos(ax), math.sin(ax)
    y, z = y * cx - z * sx, y * sx + z * cx
    return x, y, z


def _project(p, cx: float, cy: float, radius: float, dist: float = 6.0):
    x, y, z = p
    k = dist / (dist + z)
    return cx + x * radius * k, cy + y * radius * k, z


# ---------------------------------------------------------------------------
# kit
# ---------------------------------------------------------------------------


def _rr_points(x0, y0, x1, y1, r):
    r = max(0.0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    pts: list[float] = []
    corners = (
        (x1 - r, y0 + r, -90.0),
        (x1 - r, y1 - r, 0.0),
        (x0 + r, y1 - r, 90.0),
        (x0 + r, y0 + r, 180.0),
    )
    for cx, cy, start in corners:
        for i in range(_ARC_STEPS + 1):
            angle = math.radians(start + 90.0 * i / _ARC_STEPS)
            pts.append(cx + r * math.cos(angle))
            pts.append(cy + r * math.sin(angle))
    return pts


class Glass:
    def __init__(self, canvas, theme: Theme, bg: str | None = None):
        self.c = canvas
        self.t = theme
        self.bg = bg or theme.bg

    # -- primitives ------------------------------------------------------
    def rr(self, x0, y0, x1, y1, r, **kw):
        return self.c.create_polygon(_rr_points(x0, y0, x1, y1, r), **kw)

    def glow(self, x0, y0, x1, y1, r, color: str, layers: int = 4, spread: int = 6, tag=None):
        for i in range(layers):
            grow = spread * (layers - i) / layers
            alpha = 0.035 + 0.03 * (i / max(1, layers - 1))
            self.rr(x0 - grow, y0 - grow, x1 + grow, y1 + grow, r + grow,
                    fill="", outline=blend(self.bg, color, alpha), width=2,
                    tags=(tag,) if tag else ())

    def panel(self, x0, y0, x1, y1, r=20, fill=None, edge=None, hot=False,
              glow=False, tag=None):
        tags = (tag,) if tag else ()
        base = fill or self.t.surface
        if glow:
            self.glow(x0, y0, x1, y1, r, self.t.c1, 4, 8, tag)

        self.rr(x0, y0, x1, y1, r, fill=base,
                outline=blend(edge or self.t.edge, self.t.c1, 0.35 if hot else 0.0),
                width=1, tags=tags)

        # inner top highlight: the "liquid" edge
        self.rr(x0 + 1, y0 + 1, x1 - 1, y0 + 14, max(2, r - 1),
                fill=blend(base, "#FFFFFF", 0.055 if not hot else 0.085),
                outline="", tags=tags)

        # faint inner rim, bottom
        self.rr(x0 + 2, y1 - 10, x1 - 2, y1 - 1, max(2, r - 2),
                fill=blend(base, "#000000", 0.10), outline="", tags=tags)
        return tags

    def text(self, x, y, text, fill=None, font=None, anchor="w", tag=None):
        return self.c.create_text(x, y, text=text, fill=fill or self.t.ink,
                                  font=font, anchor=anchor,
                                  tags=(tag,) if tag else ())

    # -- widgets ---------------------------------------------------------
    def button(self, x0, y0, x1, y1, label, command, variant="ghost",
               font=None, tag=None):
        return Button(self, x0, y0, x1, y1, label, command, variant, font, tag)

    def toggle(self, x, y, w, h, value, command, tag=None):
        return Toggle(self, x, y, w, h, value, command, tag)

    def meter(self, x0, y0, x1, y1, ratio, tag=None):
        ratio = max(0.0, min(1.0, ratio))
        h = y1 - y0
        self.rr(x0, y0, x1, y1, h / 2, fill=blend(self.t.surface, "#000000", 0.25),
                outline=self.t.edge, width=1, tags=(tag,) if tag else ())
        if ratio > 0.004:
            end = x0 + max(h, (x1 - x0) * ratio)
            steps = max(2, int((end - x0) / 6))
            cols = self.t.gradient(steps)
            for i, col in enumerate(cols):
                sx = x0 + i * (end - x0) / steps
                ex = x0 + (i + 1) * (end - x0) / steps + 0.6
                self.rr(sx, y0, ex, y1, h / 2, fill=col, outline="",
                        tags=(tag,) if tag else ())

    # -- 3d --------------------------------------------------------------
    def solid(self, cx, cy, radius, ax, ay, tint=None, tag="anim", detail=1.0):
        """Create a persistent solid and place it. Call .place() per frame;
        the items are reused, never deleted and rebuilt."""
        s = Solid(self)
        s.place(cx, cy, radius, ax, ay, tint, detail)
        return s


class Solid:
    """Icosahedron wireframe whose canvas items live for the life of the
    screen. Items are created once and moved; nothing is deleted per frame."""

    def __init__(self, kit: Glass):
        self.k = kit
        self.c = kit.c
        t = kit.t
        self.bg = kit.bg
        self.shadow = self.c.create_oval(-9, -9, 1, 1, fill=blend(self.bg, "#000000", 0.35),
                                         outline="")
        self.edges = [self.c.create_line(0, 0, 1, 1, fill=t.bg) for _ in _EDGES]
        self.dots = [self.c.create_oval(0, 0, 1, 1, fill=t.bg, outline="")
                     for _ in _VERTS]
        self.ramp = [blend(self.bg, t.c1, 0.08 + i * 0.035) for i in range(16)]
        self._efill = [-1] * len(_EDGES)
        self._dfill = [-1] * len(_VERTS)

    def place(self, cx, cy, radius, ax, ay, tint=None, detail=1.0):
        c = self.c

        c.coords(self.shadow, cx - radius * 0.75, cy + radius * 0.85,
                 cx + radius * 0.75, cy + radius * 1.05)

        rotated = [_rotate(v, ax, ay) for v in _VERTS]
        pts = [_project(p, cx, cy, radius) for p in rotated]

        for idx, (i, j) in enumerate(_EDGES):
            z = (rotated[i][2] + rotated[j][2]) / 2
            depth = min(1.0, max(0.0, (z + 1.9) / 3.8))
            bucket = int((1 - depth) * 15)
            if bucket != self._efill[idx]:
                self._efill[idx] = bucket
                c.itemconfigure(self.edges[idx], fill=self.ramp[bucket])
            c.coords(self.edges[idx], pts[i][0], pts[i][1], pts[j][0], pts[j][1])

        for idx, p in enumerate(pts):
            depth = min(1.0, max(0.0, (rotated[idx][2] + 1.9) / 3.8))
            bucket = min(15, 6 + int((1 - depth) * 9))
            if bucket != self._dfill[idx]:
                self._dfill[idx] = bucket
                c.itemconfigure(self.dots[idx], fill=self.ramp[bucket])
            r = 1.2 + (1 - depth) * 2.0
            c.coords(self.dots[idx], p[0] - r, p[1] - r, p[0] + r, p[1] + r)


class Button:
    """Canvas button with persistent items.

    Hover and press only reconfigure colour and coordinates of items that stay
    on the canvas. Deleting the items under the pointer (the old way) made Tk
    fire Leave/Enter in a loop and froze the window.
    """

    def __init__(self, kit: Glass, x0, y0, x1, y1, label, command,
                 variant="ghost", font=None, tag=None):
        self.k = kit
        self.c = kit.c
        self.t = kit.t
        self.x0, self.y0, self.x1, self.y1 = x0, y0, x1, y1
        self.label = label
        self.command = command
        self.variant = variant
        self.font = font or ("Segoe UI", 10)
        self.tag = tag or f"btn{id(self)}"
        self.hover = False
        self.press = False
        self.enabled = True
        self._build()
        for event, handler in (
            ("<Enter>", self._enter), ("<Leave>", self._leave),
            ("<ButtonPress-1>", self._down), ("<ButtonRelease-1>", self._up),
        ):
            self.c.tag_bind(self.tag, event, handler)

    def _rect(self, x0, y0, x1, y1, r, **kw):
        return self.c.create_polygon(_rr_points(x0, y0, x1, y1, r), **kw)

    def _build(self):
        t = self.t
        c = self.c
        x0, y0, x1, y1 = self.x0, self.y0, self.x1, self.y1
        self.glow_items = []
        self.shadow = None
        if self.variant == "solid":
            for i in range(3):
                grow = 5 * (3 - i) / 3
                self.glow_items.append(
                    self._rect(x0 - grow, y0 - grow, x1 + grow, y1 + grow, 12 + grow,
                               fill="", width=2,
                               outline=blend(self.k.bg, t.c1, 0.035 + 0.03 * (i / 2))))
            self.shadow = self._rect(x0, y0 + 3, x1, y1 + 4, 12,
                                     fill=blend(self.k.bg, t.c1, 0.10), outline="")
        self.body = self._rect(x0, y0, x1, y1, 12, fill=t.surface_2,
                               outline=t.edge, width=1)
        self.top = self._rect(x0 + 1, y0 + 1, x1 - 1, y0 + (y1 - y0) * 0.55, 11,
                              fill=t.surface_2, outline="")
        self.label_item = c.create_text((x0 + x1) / 2, (y0 + y1) / 2 + 1,
                                        text=self.label, fill=t.ink, font=self.font)
        items = list(self.glow_items)
        if self.shadow is not None:
            items.append(self.shadow)
        items += [self.body, self.top, self.label_item]
        for item in items:
            c.addtag_withtag(self.tag, item)
        self.draw()

    def _palette(self):
        t = self.t
        if not self.enabled:
            return blend(t.surface_2, t.bg, 0.4), t.muted, t.edge
        if self.variant == "solid":
            top = t.c1
            if self.hover:
                top = blend(t.c1, "#FFFFFF", 0.14)
            if self.press:
                top = blend(t.c1, "#000000", 0.12)
            return top, t.on_accent, blend(top, "#FFFFFF", 0.25)
        if self.variant == "soft":
            top = t.wash
            if self.hover:
                top = blend(t.wash, t.c1, 0.16)
            if self.press:
                top = blend(t.wash, "#000000", 0.2)
            return top, t.ink, blend(t.edge, t.c1, 0.5)
        top = t.surface_2
        if self.hover:
            top = blend(t.surface_2, t.edge_hi, 0.9)
        if self.press:
            top = blend(t.surface_2, "#000000", 0.2)
        return top, t.ink, blend(t.edge, t.edge_hi, 0.6 if self.hover else 0.0)

    def draw(self):
        fill, ink, edge = self._palette()
        lift = -1 if self.hover and not self.press else 0
        if self.press:
            lift = 1
        x0, x1 = self.x0, self.x1
        y0 = self.y0 + lift
        y1 = self.y1 + lift
        c = self.c
        c.itemconfigure(self.body, fill=fill, outline=edge)
        c.coords(self.body, *_rr_points(x0, y0, x1, y1, 12))
        c.itemconfigure(self.top, fill=blend(fill, "#FFFFFF", 0.07))
        c.coords(self.top, *_rr_points(x0 + 1, y0 + 1, x1 - 1,
                                       y0 + (y1 - y0) * 0.55, 11))
        c.itemconfigure(self.label_item, text=self.label, fill=ink)
        c.coords(self.label_item, (x0 + x1) / 2, (y0 + y1) / 2 + 1)
        if self.shadow is not None:
            c.coords(self.shadow, *_rr_points(x0, y0 + 3, x1, y1 + 4, 12))

    def _enter(self, _e=None):
        self.hover = True
        self.c.configure(cursor="hand2")
        self.draw()

    def _leave(self, _e=None):
        self.hover = False
        self.press = False
        self.c.configure(cursor="")
        self.draw()

    def _down(self, _e=None):
        self.press = True
        self.draw()

    def _up(self, _e=None):
        fire = self.press and self.hover
        self.press = False
        self.draw()
        if fire and self.enabled and self.command:
            self.command()

    def set_label(self, label: str):
        if label != self.label:
            self.label = label
            self.draw()


class Toggle:
    def __init__(self, kit: Glass, x, y, w, h, value, command, tag=None):
        self.k = kit
        self.c = kit.c
        self.t = kit.t
        self.x, self.y, self.w, self.h = x, y, w, h
        self.value = bool(value)
        self.command = command
        self.tag = tag or f"tog{id(self)}"
        self.draw()
        self.c.tag_bind(self.tag, "<ButtonRelease-1>", self._flip)
        self.c.tag_bind(self.tag, "<Enter>", lambda _e: self.c.configure(cursor="hand2"))
        self.c.tag_bind(self.tag, "<Leave>", lambda _e: self.c.configure(cursor=""))

    def draw(self):
        self.c.delete(self.tag)
        on = self.value
        track = self.t.c1 if on else self.t.surface_3
        self.k.rr(self.x, self.y, self.x + self.w, self.y + self.h, self.h / 2,
                  fill=track, outline=blend(track, "#FFFFFF", 0.12), width=1,
                  tags=(self.tag,))
        knob = self.h - 6
        cx = self.x + self.w - knob - 3 if on else self.x + 3
        self.c.create_oval(cx, self.y + 3, cx + knob, self.y + 3 + knob,
                           fill=self.t.on_accent if on else self.t.ink,
                           outline="", tags=(self.tag,))

    def _flip(self, _e=None):
        self.value = not self.value
        self.draw()
        if self.command:
            self.command(self.value)
