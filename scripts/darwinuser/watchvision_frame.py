#!/usr/bin/env python3
"""mo-4zvmmv: watchvision_frame.py PLATFORM SCREEN.png   is examples/sim-probe on this screen of a simulated device?

The probe fills its window with one colour (COLOUR) that none of Apple's own screens uses: the boot logo and the watch face have no pixel of it.
On watchOS the app fills the display. The software renderer keeps the colour exact, and the button and the texts cover the rest.
On visionOS the window is one part of a room that RealityKit lights, so the colour is judged by its hue and a smaller share is enough.
Prints one line. Exit status 0 when the app is on the screen, 1 when it is not, 2 for a usage error or an unreadable file.
  watchvision_frame.py --self-test
"""
import colorsys, os, sys, tempfile, zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from imgcmp import PNGError, read_png, write_png

COLOUR = (0, 153, 102)                               # SimProbe.swift: sRGB 0, 0.6, 0.4
SHARE = {"watchos": 0.6, "visionos": 0.02}           # the smallest part of the display that must have the colour


def is_probe(platform, r, g, b):
    if platform == "watchos":
        return max(abs(r - COLOUR[0]), abs(g - COLOUR[1]), abs(b - COLOUR[2])) <= 2
    h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
    return abs(h - 4 / 9) <= 0.04 and s >= 0.5 and v >= 0.2     # 160 degrees, the hue of COLOUR


def share(platform, path):
    w, h, px = read_png(path)[:3]
    counts = {}
    for i in range(0, len(px), 4):
        k = bytes(px[i:i + 3]); counts[k] = counts.get(k, 0) + 1
    return w, h, sum(n for k, n in counts.items() if is_probe(platform, *k)) / (w * h)


def self_test():
    def screen(w, h, back, window):
        px = bytearray()
        for y in range(h):
            for x in range(w):
                px += bytes((window if h // 4 <= y < 3 * h // 4 and w // 4 <= x < 3 * w // 4 else back) + (255,))
        return w, h, bytes(px)
    probe, black, sky = COLOUR, (0, 0, 0), (120, 150, 190)
    cases = [("watchos", screen(40, 40, probe, (70, 177, 145)), True), ("watchos", screen(40, 40, black, probe), False), ("watchos", screen(40, 40, black, black), False),
             ("visionos", screen(40, 40, sky, probe), True), ("visionos", screen(40, 40, sky, (8, 120, 82)), True), ("visionos", screen(40, 40, sky, sky), False),
             ("visionos", screen(40, 40, (40, 90, 40), black), False)]
    bad = []
    with tempfile.TemporaryDirectory() as d:
        for i, (platform, (w, h, px), want) in enumerate(cases):
            p = os.path.join(d, "%d.png" % i); write_png(p, w, h, px)
            got = share(platform, p)[2]
            if (got >= SHARE[platform]) != want: bad.append((i, platform, got, want))
    print("watchvision_frame self-test: %d screens: %s" % (len(cases), "PASS" if not bad else "FAIL %r" % bad))
    return 1 if bad else 0


def main():
    a = sys.argv[1:]
    if a == ["--self-test"]: return self_test()
    if len(a) != 2 or a[0] not in SHARE:
        print(__doc__, file=sys.stderr); return 2
    try: w, h, got = share(*a)
    except (OSError, PNGError, zlib.error) as e:
        print("watchvision_frame: %s" % e, file=sys.stderr); return 2
    ok = got >= SHARE[a[0]]
    print("%s screen %dx%d: %.1f%% has the app's colour (at least %.1f%% needed): %s" % (a[0], w, h, 100 * got, 100 * SHARE[a[0]], "the app is on the screen" if ok else "NOT the app"))
    return 0 if ok else 1


if __name__ == "__main__": sys.exit(main())
