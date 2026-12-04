"""Draw the Whatnot Analytics icons in plain Python (no extra packages).

    python tools\\make_icon.py [--target DIR]

Writes <target>\\web\\wna.ico and <target>\\web\\wna-stop.ico (default target: this project). The picture is a
rising line chart on a dark blue rounded square; the stop icon adds a red square. tools\\install.py calls this
for the installed copy, and the web page uses wna.ico as its tab icon.
"""
import argparse
import math
import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SIZES = (16, 24, 32, 48, 64, 256)

BG = (18, 44, 92)
GRID = (52, 84, 140)
LINE = (255, 255, 255)
DOT = (242, 166, 0)
RED = (214, 40, 48)
WHITE = (255, 255, 255)
POINTS = ((0.16, 0.70), (0.38, 0.52), (0.56, 0.62), (0.84, 0.26))


def _seg_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def _colour(x, y, stop):
    """Colour (r, g, b) at a point of the unit square, or None outside the rounded square."""
    r = 0.2
    qx, qy = max(abs(x - 0.5) - (0.5 - r), 0), max(abs(y - 0.5) - (0.5 - r), 0)
    if math.hypot(qx, qy) > r:
        return None
    col = BG
    if 0.14 <= x <= 0.86 and abs(y - 0.82) < 0.018:            # the baseline
        col = GRID
    d = min(_seg_dist(x, y, *POINTS[i], *POINTS[i + 1]) for i in range(len(POINTS) - 1))
    if d < 0.05:
        col = LINE
    if math.hypot(x - POINTS[-1][0], y - POINTS[-1][1]) < 0.105:
        col = DOT
    if stop:                                                    # red "stop" badge, lower right
        def inside(lo, hi):
            return lo <= x <= hi and lo <= y <= hi
        if inside(0.54, 0.98):
            col = WHITE
        if inside(0.58, 0.94):
            col = RED
        if inside(0.69, 0.83):
            col = WHITE
    return col


def render(size, stop=False):
    """RGBA rows with a PNG filter byte each, 4 x 4 samples per pixel for smooth edges."""
    ss = 4
    out = bytearray()
    for j in range(size):
        out.append(0)
        for i in range(size):
            acc = [0, 0, 0, 0]
            for sj in range(ss):
                for si in range(ss):
                    c = _colour((i + (si + 0.5) / ss) / size, (j + (sj + 0.5) / ss) / size, stop)
                    if c:
                        acc[0] += c[0]
                        acc[1] += c[1]
                        acc[2] += c[2]
                        acc[3] += 1
            n = acc[3]
            out += bytes((acc[0] // n, acc[1] // n, acc[2] // n, round(255 * n / (ss * ss)))) if n else b"\0\0\0\0"
    return bytes(out)


def png(size, raw):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def ico_bytes(stop=False):
    images = [(s, png(s, render(s, stop))) for s in SIZES]
    head = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, blobs = b"", b""
    for s, data in images:
        entries += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
        blobs += data
    return head + entries + blobs


def make_icons(target=ROOT):
    """Write both icons under <target>/web and return their paths."""
    web = Path(target) / "web"
    web.mkdir(parents=True, exist_ok=True)
    main, stop = web / "wna.ico", web / "wna-stop.ico"
    main.write_bytes(ico_bytes(False))
    stop.write_bytes(ico_bytes(True))
    return main, stop


def main(argv=None):
    ap = argparse.ArgumentParser(description="Draw the Whatnot Analytics icons")
    ap.add_argument("--target", default=str(ROOT), help="code folder whose web\\ gets the icons (default: this project)")
    a = ap.parse_args(argv)
    for p in make_icons(a.target):
        print("made", p)


if __name__ == "__main__":
    main()
