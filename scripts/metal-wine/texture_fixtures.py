#!/usr/bin/env python3 -I
"""Write the TextureConverter fixtures of examples/texture-fixtures (4.INIX-409): the same bytes on every run, so the Wine run and the macOS oracle read identical inputs.

  texture_fixtures.py DIR      writes swatch.png (64x48), odd.png (100x75), sky.exr, sky.hdr (64x64)
swatch.png: top band a grey ramp (x * 4), middle band eight flat colours (red, green, blue, cyan, magenta, yellow, mid grey, white), bottom band a fixed colour (200, 100, 50) whose alpha is x * 4.
"""
import os, pathlib, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import texture as T

COLOURS = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (0, 255, 255), (255, 0, 255), (255, 255, 0), (128, 128, 128), (255, 255, 255)]


def swatch(x, y):
    if y < 16: return (x * 4, x * 4, x * 4, 255)
    if y < 32: return COLOURS[x // 8] + (255,)
    return (200, 100, 50, x * 4)


def write(d):
    d = pathlib.Path(d); d.mkdir(parents=True, exist_ok=True)
    (d / "swatch.png").write_bytes(T.png(64, 48, swatch))
    (d / "odd.png").write_bytes(T.png(100, 75, lambda x, y: (x * 2, y * 3, x + y), alpha=False))
    (d / "sky.exr").write_bytes(T.exr(64, 64))
    (d / "sky.hdr").write_bytes(T.radiance_hdr(64, 64))


if __name__ == "__main__":
    if len(sys.argv) != 2: sys.exit(__doc__)
    write(sys.argv[1])
