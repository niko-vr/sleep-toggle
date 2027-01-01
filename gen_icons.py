"""Generate the two tray icons (32-bit BMP ICO, no third-party libraries).

sleep_allowed.ico - dim blue circle with a crescent moon (sleep will happen)
sleep_blocked.ico - warm circle with a bright sun (sleep is blocked)

Linux and Mac builds also get PNG copies of the same drawings.
"""

import math
import os
import struct
import zlib

OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
SIZES = (16, 24, 32, 48, 64, 128, 256)
SS = 4  # supersampling factor per axis


def circle(x, y, cx, cy, r):
    return (x - cx) ** 2 + (y - cy) ** 2 <= r * r


def allowed(x, y):
    if not circle(x, y, 0.5, 0.5, 0.47):
        return (0, 0, 0, 0)
    moon = circle(x, y, 0.44, 0.50, 0.29) and not circle(x, y, 0.60, 0.40, 0.26)
    if moon:
        return (176, 214, 255, 255)
    if circle(x, y, 0.5, 0.5, 0.44):
        return (38, 56, 86, 255)
    return (22, 32, 50, 255)


def blocked(x, y):
    if not circle(x, y, 0.5, 0.5, 0.47):
        return (0, 0, 0, 0)
    d = math.hypot(x - 0.5, y - 0.5)
    if d <= 0.21:
        return (255, 198, 66, 255)
    if 0.26 <= d <= 0.40:
        angle = math.atan2(y - 0.5, x - 0.5)
        step = math.pi / 4
        dev = abs(((angle + step / 2) % step) - step / 2)
        if dev < 0.24:
            return (255, 198, 66, 255)
    if d <= 0.44:
        return (78, 45, 18, 255)
    return (52, 30, 12, 255)


def render(size, rule):
    rows = []
    for py in range(size):
        row = []
        for px in range(size):
            sr = sg = sb = sa = 0
            for sy in range(SS):
                for sx in range(SS):
                    x = (px * SS + sx + 0.5) / (size * SS)
                    y = (py * SS + sy + 0.5) / (size * SS)
                    r, g, b, a = rule(x, y)
                    sr += r * a
                    sg += g * a
                    sb += b * a
                    sa += a
            if sa:
                row.append((round(sr / sa), round(sg / sa), round(sb / sa), round(sa / (SS * SS))))
            else:
                row.append((0, 0, 0, 0))
        rows.append(row)
    return rows


def bmp_image(size, rows):
    header = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, 0, 0, 0, 0, 0)
    pixels = bytearray()
    for row in reversed(rows):
        for r, g, b, a in row:
            pixels += bytes((b, g, r, a))
    mask_stride = ((size + 31) // 32) * 4
    pixels += b"\x00" * (mask_stride * size)
    return header + bytes(pixels)


def write_ico(path, rule):
    images = [(s, bmp_image(s, render(s, rule))) for s in SIZES]
    out = bytearray(struct.pack("<HHH", 0, 1, len(images)))
    offset = 6 + 16 * len(images)
    for size, data in images:
        dim = 0 if size >= 256 else size
        out += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    for _, data in images:
        out += data
    with open(path, "wb") as handle:
        handle.write(out)
    print("wrote %s (%d bytes)" % (path, len(out)))


def png_chunk(tag, data):
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def write_png(path, rule, size=64):
    rows = render(size, rule)
    raw = bytearray()
    for row in rows:
        raw.append(0)
        for r, g, b, a in row:
            raw += bytes((r, g, b, a))
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", ihdr)
    png += png_chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += png_chunk(b"IEND", b"")
    with open(path, "wb") as handle:
        handle.write(png)
    print("wrote %s (%d bytes)" % (path, len(png)))


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    write_ico(os.path.join(OUT_DIR, "sleep_allowed.ico"), allowed)
    write_ico(os.path.join(OUT_DIR, "sleep_blocked.ico"), blocked)
    write_png(os.path.join(OUT_DIR, "sleep_allowed.png"), allowed)
    write_png(os.path.join(OUT_DIR, "sleep_blocked.png"), blocked)


if __name__ == "__main__":
    main()
