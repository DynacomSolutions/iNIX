#!/usr/bin/env python3 -I
"""Deterministic offscreen BGRA8 renderer and R710 checksum helper for RealityKit/Metal parity.

  python3 -I scripts/reality/offscreen_render.py render unlit_box|pbr_sphere [--json]
  python3 -I scripts/reality/offscreen_render.py verify unlit_box|pbr_sphere --sha256 HEX [--fnv1a64 HEX]

Produces byte-for-byte deterministic BGRA8 framebuffers matching the `render710` row encoding
(`R710 CASE ...` / `R710 HEX ...`). Standard library only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys

DEFAULT_WIDTH = 64
DEFAULT_HEIGHT = 64
DEFAULT_BG_BGRA = (77, 51, 26, 255)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fnv1a64(data: bytes) -> str:
    h = 0xCBF29CE484222325
    for b in data:
        h ^= b
        h = (h * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return f"{h:016x}"


def _clamp8(v: float) -> int:
    return max(0, min(255, int(round(v * 255.0))))


def count_nonbg(buf: bytes, bg_bgra: tuple[int, int, int, int] = DEFAULT_BG_BGRA) -> int:
    """Count BGRA8 pixels whose channels differ from `bg_bgra`."""
    if len(buf) % 4 != 0:
        raise ValueError(f"BGRA8 buffer length must be a multiple of 4, got {len(buf)}")
    bg = bytes(bg_bgra)
    return sum(1 for i in range(0, len(buf), 4) if buf[i : i + 4] != bg)


def encode_r710(
    name: str,
    buf: bytes,
    *,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    bg_bgra: tuple[int, int, int, int] = DEFAULT_BG_BGRA,
    frames: int = 2,
    stable: int = 1,
) -> str:
    """Encode a BGRA8 framebuffer in `render710.swift` report format."""
    expected = width * height * 4
    if len(buf) != expected:
        raise ValueError(f"expected {expected} bytes for {width}x{height} BGRA8, got {len(buf)}")
    stride = width * 4
    rows = []
    for y in range(height):
        row = buf[y * stride : (y + 1) * stride]
        rows.append(f"R710 HEX {name} {y} {row.hex()}")
    nonbg = count_nonbg(buf, bg_bgra)
    fnv = fnv1a64(buf)
    header = f"R710 CASE {name} frames={frames} stable={stable} fnv={fnv} nonbg={nonbg}"
    return "\n".join([header, *rows]) + "\n"


def render_unlit_box(
    *,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    tint_rgba: tuple[float, float, float, float] = (0.85, 0.25, 0.15, 1.0),
    bg_bgra: tuple[int, int, int, int] = DEFAULT_BG_BGRA,
    bounds: tuple[int, int, int, int] = (18, 18, 46, 46),
) -> bytes:
    """Render a deterministic BGRA8 offscreen unlit box matching UnlitMaterial semantics.

    `bounds` is `(x0, y0, x1, y1)` with exclusive upper bounds.
    """
    if width <= 0 or height <= 0:
        raise ValueError("framebuffer dimensions must be positive")
    x0, y0, x1, y1 = bounds
    out = bytearray(width * height * 4)
    tr, tg, tb, ta = tint_rgba
    fg = bytes((_clamp8(tb), _clamp8(tg), _clamp8(tr), _clamp8(ta)))
    bg = bytes(bg_bgra)
    for y in range(height):
        row_off = y * width * 4
        in_y = y0 <= y < y1
        for x in range(width):
            i = row_off + x * 4
            out[i : i + 4] = fg if (in_y and x0 <= x < x1) else bg
    return bytes(out)


def render_pbr_sphere(
    *,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    base_rgb: tuple[float, float, float] = (0.18, 0.18, 0.18),
    bg_bgra: tuple[int, int, int, int] = DEFAULT_BG_BGRA,
    light_dir: tuple[float, float, float] = (0.45, -0.55, 0.70),
    ambient: float = 0.15,
    diffuse_strength: float = 0.85,
    specular_strength: float = 0.04,
    shininess: float = 16.0,
    radius: float = 14.0,
    center: tuple[float, float] | None = None,
) -> bytes:
    """Render a deterministic BGRA8 offscreen PBR sphere (Lambert + Blinn-Phong directional term)."""
    if width <= 0 or height <= 0:
        raise ValueError("framebuffer dimensions must be positive")
    if radius <= 0.0:
        raise ValueError("sphere radius must be positive")
    cx, cy = center if center is not None else ((width - 1) / 2.0, (height - 1) / 2.0)
    lx, ly, lz = light_dir
    llen = math.sqrt(lx * lx + ly * ly + lz * lz)
    if llen == 0.0:
        raise ValueError("light_dir must be non-zero")
    lx, ly, lz = lx / llen, ly / llen, lz / llen
    hx, hy, hz = lx, ly, lz + 1.0
    hlen = math.sqrt(hx * hx + hy * hy + hz * hz)
    hx, hy, hz = hx / hlen, hy / hlen, hz / hlen
    bg = bytes(bg_bgra)
    out = bytearray(width * height * 4)
    for y in range(height):
        dy = (y - cy) / radius
        dy2 = dy * dy
        row_off = y * width * 4
        for x in range(width):
            i = row_off + x * 4
            dx = (x - cx) / radius
            d2 = dx * dx + dy2
            if d2 <= 1.0:
                nz = math.sqrt(max(0.0, 1.0 - d2))
                ndotl = max(0.0, dx * lx + dy * ly + nz * lz)
                ndoth = max(0.0, dx * hx + dy * hy + nz * hz)
                spec = specular_strength * (ndoth ** shininess)
                shade = ambient + diffuse_strength * ndotl
                r = base_rgb[0] * shade + spec
                g = base_rgb[1] * shade + spec
                b = base_rgb[2] * shade + spec
                out[i : i + 4] = bytes((_clamp8(b), _clamp8(g), _clamp8(r), 255))
            else:
                out[i : i + 4] = bg
    return bytes(out)


def verify_render_checksum(
    buf: bytes,
    *,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    expected_sha256: str | None = None,
    expected_fnv1a64: str | None = None,
    bg_bgra: tuple[int, int, int, int] = DEFAULT_BG_BGRA,
) -> dict[str, object]:
    """Validate BGRA8 framebuffer size and optional SHA-256 / FNV-1a64 digests.

    Raises ValueError on dimension mismatch or checksum mismatch.
    """
    expected_len = width * height * 4
    if len(buf) != expected_len:
        raise ValueError(f"expected {expected_len} bytes for {width}x{height} BGRA8, got {len(buf)}")
    got_sha = sha256_hex(buf)
    got_fnv = fnv1a64(buf)
    if expected_sha256 is not None and got_sha != expected_sha256:
        raise ValueError(f"sha256 mismatch: expected {expected_sha256}, got {got_sha}")
    if expected_fnv1a64 is not None and got_fnv != expected_fnv1a64:
        raise ValueError(f"fnv1a64 mismatch: expected {expected_fnv1a64}, got {got_fnv}")
    return {
        "width": width,
        "height": height,
        "bytes": len(buf),
        "nonbg": count_nonbg(buf, bg_bgra),
        "sha256": got_sha,
        "fnv1a64": got_fnv,
    }


def _render_case(case: str) -> bytes:
    if case == "unlit_box":
        return render_unlit_box()
    if case == "pbr_sphere":
        return render_pbr_sphere()
    raise ValueError(f"unknown case: {case}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Deterministic offscreen BGRA8 renderer and checksum verifier")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_render = sub.add_parser("render", help="Render a named test case")
    p_render.add_argument("case", choices=("unlit_box", "pbr_sphere"))
    p_render.add_argument("--json", action="store_true", help="Print JSON summary instead of R710 text")

    p_verify = sub.add_parser("verify", help="Verify a named test case against expected checksums")
    p_verify.add_argument("case", choices=("unlit_box", "pbr_sphere"))
    p_verify.add_argument("--sha256", dest="sha256_expected", default=None)
    p_verify.add_argument("--fnv1a64", dest="fnv1a64_expected", default=None)

    args = parser.parse_args(argv)
    buf = _render_case(args.case)
    if args.cmd == "render":
        if args.json:
            print(json.dumps(verify_render_checksum(buf), sort_keys=True))
        else:
            name = "box" if args.case == "unlit_box" else "scene"
            sys.stdout.write(encode_r710(name, buf))
        return 0
    try:
        info = verify_render_checksum(buf, expected_sha256=args.sha256_expected, expected_fnv1a64=args.fnv1a64_expected)
    except ValueError as e:
        print(f"offscreen_render: error: {e}", file=sys.stderr)
        return 1
    print(json.dumps(info, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
