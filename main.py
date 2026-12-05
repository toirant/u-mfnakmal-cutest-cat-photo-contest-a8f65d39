#!/usr/bin/env python3
"""Cutest Cat Photo Contest entry — a code-drawn illustration.

Draws one original cute kitten illustration (a ginger kitten named Milo
peeking out of a cardboard box, paws over the rim, a ball of yarn beside
it) and writes it to /output/entry.png.

Everything is pure Python standard library: the grading sandbox is a
python:3.13-slim image with no third-party packages, so this file ships
its own tiny software rasterizer (2x supersampling, row-slice fills) and
its own PNG encoder (zlib + struct). No network, no files read, no
randomness — the picture is fully deterministic.

Run:  python3 main.py            (writes /output/entry.png)
      OUT=/tmp/out python3 main.py   (override the output directory)
"""

import math
import os
import struct
import sys
import zlib

# ---------------------------------------------------------------------------
# Canvas
# ---------------------------------------------------------------------------

W, H = 1024, 1024          # final image size (gate: at most 1024x1024)
SS = 2                     # supersample factor for smooth edges
SW, SH = W * SS, H * SS    # working buffer size
MAX_BYTES = 1_048_576      # gate: at most 1 MiB


def rgb(hex_color):
    """'#F7C98B' -> (247, 201, 139)."""
    hex_color = hex_color.lstrip("#")
    return tuple(int(hex_color[i:i + 2], 16) for i in (0, 2, 4))


def blend(over, under, alpha):
    """Blend color `over` (rgb tuple) onto `under` at opacity `alpha`."""
    return tuple(round(o * alpha + u * (1.0 - alpha)) for o, u in zip(over, under))


class Canvas:
    """An RGB bytearray buffer with row-slice shape fills."""

    def __init__(self, width, height):
        self.w = width
        self.h = height
        self.px = bytearray(width * height * 3)

    def _fill_row(self, y, x0, x1, color):
        """Fill pixels x0..x1 (inclusive) on row y with a solid color."""
        if y < 0 or y >= self.h:
            return
        x0 = max(0, x0)
        x1 = min(self.w - 1, x1)
        if x1 < x0:
            return
        r, g, b = color
        row = self.px[y * self.w * 3:(y + 1) * self.w * 3]
        row[x0 * 3:(x1 + 1) * 3] = bytes((r, g, b)) * (x1 - x0 + 1)
        self.px[y * self.w * 3:(y + 1) * self.w * 3] = row

    def fill_rect(self, x0, y0, x1, y1, color):
        for y in range(y0, y1 + 1):
            self._fill_row(y, x0, x1, color)

    def ellipse(self, cx, cy, rx, ry, color):
        """Filled ellipse centred on (cx, cy) with radii (rx, ry)."""
        if rx <= 0 or ry <= 0:
            return
        for y in range(max(0, cy - ry), min(self.h, cy + ry + 1)):
            dy = (y - cy) / ry
            dx = rx * math.sqrt(max(0.0, 1.0 - dy * dy))
            self._fill_row(y, int(cx - dx), int(cx + dx), color)

    def circle(self, cx, cy, r, color):
        self.ellipse(cx, cy, r, r, color)

    def polygon(self, points, color):
        """Filled polygon, scanline fill (points: list of (x, y))."""
        if len(points) < 3:
            return
        ys = [p[1] for p in points]
        y_min, y_max = max(0, min(ys)), min(self.h - 1, max(ys))
        edges = []
        n = len(points)
        for i in range(n):
            x0, y0 = points[i]
            x1, y1 = points[(i + 1) % n]
            if y0 != y1:
                edges.append((x0, y0, x1, y1))
        for y in range(y_min, y_max + 1):
            xs = []
            for x0, y0, x1, y1 in edges:
                if min(y0, y1) <= y < max(y0, y1):
                    xs.append(x0 + (y - y0) * (x1 - x0) / (y1 - y0))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self._fill_row(y, int(xs[i]), int(xs[i + 1]), color)

    def rounded_rect(self, x0, y0, x1, y1, r, color):
        """Filled rectangle with rounded corners of radius r."""
        r = min(r, (x1 - x0) // 2, (y1 - y0) // 2)
        self.fill_rect(x0 + r, y0, x1 - r, y1, color)
        self.fill_rect(x0, y0 + r, x1, y1 - r, color)
        for cx, cy in ((x0 + r, y0 + r), (x1 - r, y0 + r),
                       (x0 + r, y1 - r), (x1 - r, y1 - r)):
            self.ellipse(cx, cy, r, r, color)

    def thick_line(self, x0, y0, x1, y1, width, color):
        """A line drawn by stamping circles along it (for whiskers, yarn)."""
        steps = int(max(abs(x1 - x0), abs(y1 - y0))) + 1
        r = max(1, width // 2)
        for i in range(steps + 1):
            t = i / max(1, steps)
            x = int(round(x0 + (x1 - x0) * t))
            y = int(round(y0 + (y1 - y0) * t))
            self.circle(x, y, r, color)

    def arc(self, cx, cy, rx, ry, a0, a1, width, color):
        """An elliptical arc (angles in radians), drawn as a thick line."""
        steps = max(8, int(abs(a1 - a0) * max(rx, ry) / 3))
        prev = None
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            p = (int(cx + rx * math.cos(a)), int(cy + ry * math.sin(a)))
            if prev is not None:
                self.thick_line(prev[0], prev[1], p[0], p[1], width, color)
            prev = p


# ---------------------------------------------------------------------------
# PNG encoding (pure stdlib)
# ---------------------------------------------------------------------------

def png_bytes(rgb_rows, width, height):
    """Encode a list of RGB byte rows as a PNG (filter 0 per row)."""
    raw = bytearray()
    for row in rgb_rows:
        raw.append(0)
        raw.extend(row)
    compressed = zlib.compress(bytes(raw), 6)

    def chunk(kind, data):
        out = struct.pack(">I", len(data)) + kind + data
        return out + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", compressed)
            + chunk(b"IEND", b""))


def downsample(canvas):
    """Average each SS x SS block down to one pixel (box filter)."""
    out = []
    px = canvas.px
    w = canvas.w
    for oy in range(H):
        row = bytearray(W * 3)
        y0 = oy * SS
        for ox in range(W):
            x0 = ox * SS
            s0 = s1 = s2 = 0
            for dy in range(SS):
                base = ((y0 + dy) * w + x0) * 3
                for dx in range(SS):
                    o = base + dx * 3
                    s0 += px[o]
                    s1 += px[o + 1]
                    s2 += px[o + 2]
            n = SS * SS
            row[ox * 3] = (s0 + n // 2) // n
            row[ox * 3 + 1] = (s1 + n // 2) // n
            row[ox * 3 + 2] = (s2 + n // 2) // n
        out.append(bytes(row))
    return out

# ---------------------------------------------------------------------------
# Palette (soft, warm, kitten-friendly)
# ---------------------------------------------------------------------------

CREAM_TOP = rgb("#FDEBD2")     # background, top
CREAM_BOT = rgb("#F6D9AE")     # background, bottom
GLOW = rgb("#FFF6E0")          # warm sunlight glow
FUR = rgb("#F7C98B")           # ginger kitten fur
FUR_DARK = rgb("#E8A05C")      # tabby stripes
FUR_LIGHT = rgb("#FDEBCF")     # muzzle, chest, paws
EAR_PINK = rgb("#F2A0A8")      # inner ears
EYE_AMBER = rgb("#E89B3C")     # big amber eyes
EYE_LINE = rgb("#8A5A33")      # eye outline, nose shadow, whiskers
NOSE = rgb("#E87A8A")          # tiny pink nose
BLUSH = rgb("#F5A8A0")         # cheek blush
KRAFT = rgb("#C99A67")         # cardboard box
KRAFT_LIGHT = rgb("#D6AC7C")   # box rim / flaps
KRAFT_DARK = rgb("#A87B4F")    # box shading
BOX_IN = rgb("#7A5230")        # dark box interior
LABEL_BG = rgb("#FFF6E6")      # name tag on the box
YARN = rgb("#E2604F")          # coral yarn ball
YARN_DARK = rgb("#C74334")     # yarn thread lines
WHITE = (255, 255, 255)
BLACK = (20, 16, 12)

S = SS  # scale helper: scene coordinates are in final 1024 space


def sc(v):
    """Scale a final-space coordinate to working-buffer space."""
    return v * S


# ---------------------------------------------------------------------------
# Background: warm vertical gradient, sunlight glow, soft bokeh, vignette
# ---------------------------------------------------------------------------

def background_color(x, y):
    """The background colour at final-space (x, y), before any shapes."""
    t = y / (H - 1)
    base = tuple(round(CREAM_TOP[i] + (CREAM_BOT[i] - CREAM_TOP[i]) * t)
                 for i in range(3))
    # Warm sunlight glow, upper left.
    dx, dy = x - 330, y - 240
    d = math.sqrt(dx * dx + dy * dy) / 560.0
    glow = max(0.0, 1.0 - d)
    glow = glow * glow * 0.55
    base = blend(GLOW, base, glow)
    # Gentle vignette: darken the far corners a touch.
    vx, vy = (x - W / 2) / (W / 2), (y - H / 2) / (H / 2)
    vig = max(0.0, math.sqrt(vx * vx + vy * vy) - 0.82) * 0.35
    base = tuple(round(c * (1.0 - min(0.18, vig))) for c in base)
    return base


def draw_background(cv):
    # Compute the background at final resolution (1M pixels, a few
    # arithmetic ops each), then expand 2x into the working buffer —
    # the gradient is smooth, so nearest-neighbour expansion is exact.
    small = bytearray(W * H * 3)
    for y in range(H):
        for x in range(W):
            c = background_color(x, y)
            o = (y * W + x) * 3
            small[o], small[o + 1], small[o + 2] = c
    for y in range(SH):
        src = small[(y // SS) * W * 3:(y // SS + 1) * W * 3]
        row = bytearray(SW * 3)
        for x in range(W):
            row[x * 6:x * 6 + 3] = src[x * 3:x * 3 + 3]
            row[x * 6 + 3:x * 6 + 6] = src[x * 3:x * 3 + 3]
        cv.px[y * SW * 3:(y + 1) * SW * 3] = row
    # Soft bokeh dots, pre-blended against the local background colour.
    for (bx, by, br, alpha) in ((150, 180, 46, 0.28), (880, 150, 34, 0.30),
                                (920, 420, 26, 0.22), (120, 520, 30, 0.20),
                                (860, 700, 20, 0.18), (700, 120, 22, 0.24)):
        cv.circle(sc(bx), sc(by), sc(br),
                  blend(WHITE, background_color(bx, by), alpha))


# ---------------------------------------------------------------------------
# Tiny 5x7 bitmap font (only the glyphs the name tag needs)
# ---------------------------------------------------------------------------

FONT_5X7 = {
    "M": ("#...#", "##.##", "#.#.#", "#.#.#", "#...#", "#...#", "#...#"),
    "I": ("#####", "..#..", "..#..", "..#..", "..#..", "..#..", "#####"),
    "L": ("#....", "#....", "#....", "#....", "#....", "#....", "#####"),
    "O": (".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."),
}


def draw_text(cv, text, x, y, scale, color):
    """Draw text with the bitmap font; x, y in working-buffer pixels."""
    cx = x
    for ch in text:
        glyph = FONT_5X7.get(ch)
        if glyph is None:
            cx += 6 * scale
            continue
        for row, line in enumerate(glyph):
            for col, bit in enumerate(line):
                if bit == "#":
                    cv.fill_rect(cx + col * scale, y + row * scale,
                                 cx + (col + 1) * scale - 1,
                                 y + (row + 1) * scale - 1, color)
        cx += 6 * scale


# ---------------------------------------------------------------------------
# The kitten
# ---------------------------------------------------------------------------

def draw_kitten(cv):
    # --- ears (behind the head) -------------------------------------------
    cv.polygon([(sc(338), sc(322)), (sc(306), sc(176)), (sc(462), sc(288))], FUR)
    cv.polygon([(sc(686), sc(322)), (sc(718), sc(176)), (sc(562), sc(288))], FUR)
    cv.polygon([(sc(352), sc(300)), (sc(336), sc(216)), (sc(428), sc(282))], EAR_PINK)
    cv.polygon([(sc(672), sc(300)), (sc(688), sc(216)), (sc(596), sc(282))], EAR_PINK)

    # --- chest, visible above the box rim ---------------------------------
    cv.ellipse(sc(512), sc(700), sc(190), sc(150), FUR)

    # --- head --------------------------------------------------------------
    cv.ellipse(sc(512), sc(460), sc(215), sc(190), FUR)

    # Cheek fur tufts.
    cv.polygon([(sc(306), sc(470)), (sc(282), sc(512)), (sc(318), sc(506))], FUR)
    cv.polygon([(sc(718), sc(470)), (sc(742), sc(512)), (sc(706), sc(506))], FUR)

    # Forehead tabby stripes.
    cv.thick_line(sc(512), sc(296), sc(512), sc(344), sc(10), FUR_DARK)
    cv.thick_line(sc(470), sc(302), sc(452), sc(342), sc(9), FUR_DARK)
    cv.thick_line(sc(554), sc(302), sc(572), sc(342), sc(9), FUR_DARK)
    # Cheek stripes.
    cv.thick_line(sc(318), sc(430), sc(352), sc(446), sc(7), FUR_DARK)
    cv.thick_line(sc(706), sc(430), sc(672), sc(446), sc(7), FUR_DARK)

    # Lighter muzzle patch.
    cv.ellipse(sc(512), sc(560), sc(95), sc(70), FUR_LIGHT)

    # --- big amber eyes ----------------------------------------------------
    for ex in (428, 596):
        cv.ellipse(sc(ex), sc(452), sc(50), sc(58), EYE_LINE)
        cv.ellipse(sc(ex), sc(452), sc(44), sc(52), EYE_AMBER)
        cv.ellipse(sc(ex), sc(456), sc(17), sc(27), BLACK)
        cv.circle(sc(ex - 16), sc(432), sc(12), WHITE)
        cv.circle(sc(ex + 12), sc(474), sc(5), WHITE)

    # --- tiny pink nose, mouth, blush --------------------------------------
    cv.polygon([(sc(492), sc(548)), (sc(532), sc(548)), (sc(512), sc(574))], NOSE)
    cv.thick_line(sc(512), sc(574), sc(512), sc(588), sc(4), EYE_LINE)
    cv.arc(sc(496), sc(588), sc(16), sc(12), 0.15 * math.pi, 0.95 * math.pi, sc(4), EYE_LINE)
    cv.arc(sc(528), sc(588), sc(16), sc(12), 0.05 * math.pi, 0.85 * math.pi, sc(4), EYE_LINE)
    cv.ellipse(sc(372), sc(556), sc(34), sc(20),
               blend(BLUSH, FUR, 0.55))
    cv.ellipse(sc(652), sc(556), sc(34), sc(20),
               blend(BLUSH, FUR, 0.55))

    # --- whiskers ----------------------------------------------------------
    for (x0, y0, x1, y1) in ((430, 556, 296, 536), (430, 574, 300, 584),
                             (432, 592, 312, 626)):
        cv.thick_line(sc(x0), sc(y0), sc(x1), sc(y1), sc(3), EYE_LINE)
    for (x0, y0, x1, y1) in ((594, 556, 728, 536), (594, 574, 724, 584),
                             (592, 592, 712, 626)):
        cv.thick_line(sc(x0), sc(y0), sc(x1), sc(y1), sc(3), EYE_LINE)


def draw_box(cv):
    # Soft floor shadow under the box.
    cv.ellipse(sc(512), sc(962), sc(380), sc(34),
               blend(rgb("#E0B98A"), CREAM_BOT, 0.6))
    # Open flaps leaning outwards.
    cv.polygon([(sc(240), sc(560)), (sc(178), sc(498)), (sc(118), sc(646)),
                (sc(240), sc(700))], KRAFT_LIGHT)
    cv.polygon([(sc(784), sc(560)), (sc(846), sc(498)), (sc(906), sc(646)),
                (sc(784), sc(700))], KRAFT_LIGHT)
    # Dark interior the kitten peeks out of.
    cv.rounded_rect(sc(240), sc(556), sc(784), sc(700), sc(28), BOX_IN)


def draw_box_front(cv):
    # Front face, drawn over the kitten's chest so only head + paws show.
    cv.rounded_rect(sc(200), sc(640), sc(824), sc(950), sc(18), KRAFT)
    cv.fill_rect(sc(200), sc(640), sc(824), sc(672), KRAFT_LIGHT)
    cv.thick_line(sc(200), sc(676), sc(824), sc(676), sc(4), KRAFT_DARK)
    # Side shading for a little depth.
    cv.fill_rect(sc(200), sc(680), sc(216), sc(950), KRAFT_DARK)
    cv.fill_rect(sc(200), sc(934), sc(824), sc(950), KRAFT_DARK)
    # Name tag taped to the box.
    cv.rounded_rect(sc(437), sc(790), sc(587), sc(848), sc(12), LABEL_BG)
    draw_text(cv, "MILO", sc(462), sc(806), sc(3), EYE_LINE)


def draw_paws(cv):
    # Two front paws draped over the box rim.
    for px in (398, 626):
        cv.ellipse(sc(px), sc(648), sc(62), sc(34), FUR_LIGHT)
        cv.thick_line(sc(px - 18), sc(636), sc(px - 18), sc(668), sc(4), FUR_DARK)
        cv.thick_line(sc(px + 18), sc(636), sc(px + 18), sc(668), sc(4), FUR_DARK)


def draw_yarn(cv):
    # Coral yarn ball with wound-thread arcs, plus a loose thread
    # curling back towards the kitten's paw.
    cv.circle(sc(852), sc(872), sc(64), YARN)
    cv.arc(sc(852), sc(872), sc(52), sc(52), 0.15 * math.pi, 0.85 * math.pi, sc(5), YARN_DARK)
    cv.arc(sc(852), sc(872), sc(38), sc(38), 1.05 * math.pi, 1.75 * math.pi, sc(5), YARN_DARK)
    cv.arc(sc(852), sc(872), sc(58), sc(30), 1.15 * math.pi, 1.85 * math.pi, sc(5), YARN_DARK)
    cv.arc(sc(852), sc(872), sc(24), sc(52), 0.35 * math.pi, 0.65 * math.pi, sc(4), YARN_DARK)
    # Loose thread curling from the ball up to the kitten's right paw.
    cv.thick_line(sc(806), sc(828), sc(748), sc(742), sc(4), YARN_DARK)
    cv.thick_line(sc(748), sc(742), sc(694), sc(686), sc(4), YARN_DARK)
    cv.circle(sc(694), sc(686), sc(5), YARN_DARK)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    out_dir = os.environ.get("OUT", "/output")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "entry.png")

    cv = Canvas(SW, SH)
    draw_background(cv)
    draw_box(cv)
    draw_kitten(cv)
    draw_box_front(cv)
    draw_paws(cv)
    draw_yarn(cv)

    data = png_bytes(downsample(cv), W, H)
    with open(out_path, "wb") as fh:
        fh.write(data)

    # Gate self-check: the sealed scorer wants a whole PNG, <= 1 MiB,
    # <= 1024x1024. Fail loudly here rather than shipping a bad entry.
    if len(data) > MAX_BYTES:
        print(f"FAIL: entry.png is {len(data)} bytes, over the 1 MiB cap",
              file=sys.stderr)
        return 1
    print(f"wrote {out_path}: {W}x{H} PNG, {len(data)} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
