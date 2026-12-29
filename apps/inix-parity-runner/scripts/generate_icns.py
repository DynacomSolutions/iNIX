#!/usr/bin/env python3
"""Generate a deterministic multi-resolution AppIcon.icns for iNIX Parity Runner.

Pure Python standard library (zero external binaries required).
Renders an anti-aliased navy rounded tile with a simplified iX monogram
(white stem, action-red diamond dot, blue/white X) and packs PNG icon chunks
into a valid Apple Icon Image (.icns) container.
"""
from __future__ import annotations

import argparse
import os
import struct
import zlib

# Apple ICNS OSType -> pixel dimensions (PNG payload chunks, supported on macOS 10.7+).
ICNS_ENTRIES = [
    (b"icp4", 16),
    (b"icp5", 32),
    (b"ic11", 32),   # 16x16@2x
    (b"icp6", 64),
    (b"ic12", 64),   # 32x32@2x
    (b"ic07", 128),
    (b"ic08", 256),
    (b"ic13", 256),  # 128x128@2x
    (b"ic09", 512),
    (b"ic14", 512),  # 256x256@2x
    (b"ic10", 1024), # 512x512@2x
]


def _encode_png(width: int, height: int, rgba_rows: list[bytes]) -> bytes:
    def chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    raw = b"".join(b"\x00" + row for row in rgba_rows)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw, level=6))
        + chunk(b"IEND", b"")
    )


def _point_in_poly(px: float, py: float, poly: list[tuple[float, float]]) -> bool:
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / (yj - yi + 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _in_rounded_rect(x: float, y: float, size: float, r: float) -> bool:
    if x < 0 or y < 0 or x > size or y > size:
        return False
    cx = min(max(x, r), size - r)
    cy = min(max(y, r), size - r)
    dx = x - cx
    dy = y - cy
    return dx * dx + dy * dy <= r * r


def _render_icon(size: int) -> bytes:
    # Geometry in 1024-unit space matching scripts/brand/make_brand.py.
    scale = 1024.0 / size
    diamond = [(282.0, 251.0), (356.0, 325.0), (282.0, 399.0), (208.0, 325.0)]
    stem = [(226.0, 445.0), (338.0, 445.0), (338.0, 773.0), (226.0, 773.0)]
    x_back = [(698.0, 251.0), (816.0, 251.0), (514.0, 773.0), (396.0, 773.0)]
    x_front = [(396.0, 251.0), (514.0, 251.0), (816.0, 773.0), (698.0, 773.0)]
    x_cut = [(374.0, 251.0), (536.0, 251.0), (838.0, 773.0), (676.0, 773.0)]

    rows: list[bytes] = []
    for y in range(size):
        row = bytearray(size * 4)
        uy = (y + 0.5) * scale
        t = uy / 1024.0
        for x in range(size):
            ux = (x + 0.5) * scale
            if not _in_rounded_rect(ux, uy, 1024.0, 224.0):
                continue
            s = (ux + uy) / 2048.0
            # Navy tile gradient (#16213a -> #04080f)
            r = int(22 + (4 - 22) * s)
            g = int(33 + (8 - 33) * s)
            b = int(58 + (15 - 58) * s)

            # Subtle inner border highlight
            if not _in_rounded_rect(ux - 14.0, uy - 14.0, 996.0, 210.0):
                r = min(255, r + 18)
                g = min(255, g + 22)
                b = min(255, b + 32)

            if _point_in_poly(ux, uy, diamond):
                r = int(240 + (204 - 240) * t)
                g = int(82 + (43 - 82) * t)
                b = int(90 + (49 - 90) * t)
            elif _point_in_poly(ux, uy, stem) or _point_in_poly(ux, uy, x_front):
                r = int(255 + (214 - 255) * t)
                g = int(255 + (224 - 255) * t)
                b = int(255 + (242 - 255) * t)
            elif _point_in_poly(ux, uy, x_back) and not _point_in_poly(ux, uy, x_cut):
                r = int(90 + (45 - 90) * t)
                g = int(143 + (101 - 143) * t)
                b = int(212 + (168 - 212) * t)

            off = x * 4
            row[off] = r
            row[off + 1] = g
            row[off + 2] = b
            row[off + 3] = 255
        rows.append(bytes(row))
    return _encode_png(size, size, rows)


def build_icns(out_path: str) -> None:
    cache: dict[int, bytes] = {}
    body = bytearray()
    for ostype, dim in ICNS_ENTRIES:
        if dim not in cache:
            cache[dim] = _render_icon(dim)
        png = cache[dim]
        body += ostype + struct.pack(">I", len(png) + 8) + png
    header = b"icns" + struct.pack(">I", len(body) + 8)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "wb") as fh:
        fh.write(header + body)


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate AppIcon.icns for iNIX Parity Runner")
    parser.add_argument("--out", required=True, help="Output .icns path")
    args = parser.parse_args()
    build_icns(args.out)
    print(f"wrote {args.out} ({os.path.getsize(args.out)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
