#!/usr/bin/env python3
"""Probe catalogues for the second deepmap2 form of the 1024 px colour layers (7.INIX-440): python3 scripts/assets/make_oracle_440.py DIR [NAME...]
Writes DIR/<name>.xcassets, each an AppIcon image stack of three 1024 px layers. Back is the probe image (opaque unless the name says tr-), Middle the same colours at alpha 128 (the translucent twin)
and Front the same image with the channels rotated, alpha 255. The workflow actool-oracle.yml (scope vision440) compiles them with actool on the Mac; scripts/assets/colourdm2.py reads the cars.
Python 3.9 standard library only (the Mac runner's python3)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_oracle_237 import png, Rng, N

BASE = (30, 60, 200)
def ramp(v): return v * 255 // (N - 1)
def solid(c): return lambda x, y: c
def chan(i, f):
    """BASE with channel i (0 R, 1 G, 2 B) replaced by f(x, y)."""
    return lambda x, y: tuple(f(x, y) if k == i else BASE[k] for k in range(3))
def noise_low():
    r = Rng(440)
    return lambda x, y: (r.next() % 4 + 100, r.next() % 4 + 100, r.next() % 4 + 100)
def noise_rows():
    r = Rng(441)
    return lambda x, y: (r.next() & 255, r.next() & 255, r.next() & 255) if y < 16 or 300 <= y < 310 else BASE
def edge(x0, y0, c): return lambda x, y: c if x >= x0 and y >= y0 else BASE
def dot(x, y): return (31, 60, 200) if (x, y) == (500, 500) else BASE

# name -> (colour function of x, y, alpha function of x, y or None for 255)
PROBES = {
    "s-black": (solid((0, 0, 0)), None), "s-white": (solid((255, 255, 255)), None), "s-base": (solid(BASE), None),
    "s-low": (solid((1, 2, 3)), None), "s-mixed": (solid((255, 128, 7)), None),
    "gx-r": (chan(0, lambda x, y: ramp(x)), None), "gx-g": (chan(1, lambda x, y: ramp(x)), None), "gx-b": (chan(2, lambda x, y: ramp(x)), None),
    "gy-r": (chan(0, lambda x, y: ramp(y)), None), "gy-g": (chan(1, lambda x, y: ramp(y)), None), "gy-b": (chan(2, lambda x, y: ramp(y)), None),
    "gx-slow": (chan(0, lambda x, y: x // 128 + 30), None), "gx-down": (chan(2, lambda x, y: 255 - ramp(x)), None),
    "gxy": (lambda x, y: (ramp(x), ramp(y), ramp((x + y) // 2)), None),
    "step-x": (edge(512, 0, (31, 60, 200)), None), "step-y": (edge(0, 512, (30, 61, 200)), None), "step-big": (edge(512, 0, (230, 10, 100)), None),
    "dot": (dot, None),
    "noise-low": (noise_low(), None), "noise-rows": (noise_rows(), None),
    "tr-solid": (solid(BASE), lambda x, y: 128), "tr-grad": (chan(0, lambda x, y: ramp(x)), lambda x, y: 255 - ramp(y) // 2),
    "tr-edge": (edge(512, 0, (31, 60, 200)), lambda x, y: 255 if x < 512 else 128),
}

def layer(colour, alpha, rotate):
    out = bytearray(N * N * 4)
    for y in range(N):
        for x in range(N):
            c = colour(x, y); a = alpha(x, y) if alpha else 255; o = (y * N + x) * 4
            if rotate: c = (c[1], c[2], c[0])
            out[o:o + 4] = bytes(c + (a,))
    return bytes(out)

def write_catalogue(root, name):
    colour, alpha = PROBES[name]
    cat = os.path.join(root, name + ".xcassets"); stack = os.path.join(cat, "AppIcon.solidimagestack")
    info = '{"info":{"author":"xcode","version":1}'
    os.makedirs(stack, exist_ok=True); open(os.path.join(cat, "Contents.json"), "w").write(info + "}")
    open(os.path.join(stack, "Contents.json"), "w").write(info + ',"layers":[{"filename":"Front.solidimagestacklayer"},{"filename":"Middle.solidimagestacklayer"},{"filename":"Back.solidimagestacklayer"}]}')
    # the noise functions are stateful: each layer builds from a fresh function
    for lay in ("Front", "Middle", "Back"):
        d = os.path.join(stack, lay + ".solidimagestacklayer"); s = os.path.join(d, "Content.imageset"); os.makedirs(s, exist_ok=True)
        open(os.path.join(d, "Contents.json"), "w").write(info + "}")
        open(os.path.join(s, "Contents.json"), "w").write(info + ',"images":[{"filename":"layer.png","idiom":"vision","scale":"2x"}]}')
        colour, alpha = PROBES[name]
        if name.startswith("noise"): colour = (noise_low if name == "noise-low" else noise_rows)()
        a = alpha if lay == "Back" else (lambda x, y: 128) if lay == "Middle" else None
        open(os.path.join(s, "layer.png"), "wb").write(png(N, N, layer(colour, a, lay == "Front")))

if __name__ == "__main__":
    if len(sys.argv) < 2: sys.exit(__doc__)
    for n in PROBES:
        if len(sys.argv) > 2 and n not in sys.argv[2:]: continue
        write_catalogue(sys.argv[1], n); print(n)
