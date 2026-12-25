#!/usr/bin/env python3
"""Write the three small PNG icons of the fixture extension (web/icons/icon-48.png, icon-96.png, icon-128.png).

Usage: python3 -I examples/safari-web-extension/make_icons.py
Stdlib only. The output is the same on every run, so the committed PNGs match this script.
"""
import os, struct, zlib

HERE = os.path.dirname(os.path.abspath(__file__))


def chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def icon(size):
    """A blue square with a white disc, 8-bit RGBA."""
    c, r2 = (size - 1) / 2, (size * 0.3) ** 2
    rows = []
    for y in range(size):
        row = bytearray([0])  # filter type 0
        for x in range(size):
            inside = (x - c) ** 2 + (y - c) ** 2 <= r2
            row += bytes((255, 255, 255, 255) if inside else (24, 90, 200, 255))
        rows.append(bytes(row))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))


if __name__ == "__main__":
    out = os.path.join(HERE, "web", "icons")
    os.makedirs(out, exist_ok=True)
    for s in (48, 96, 128):
        open(os.path.join(out, f"icon-{s}.png"), "wb").write(icon(s))
