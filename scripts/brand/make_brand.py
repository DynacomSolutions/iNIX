#!/usr/bin/env python3
"""Generate the iNIX brand assets in docs/brand/ from one geometry.

  make_brand.py [--out DIR] [--render]
  make_brand.py --check

Without --render it writes only the SVG sources (stdlib only). --render also writes the PNG sizes, favicon.ico
and the social preview PNG; it needs `resvg` and ImageMagick `magick` on PATH. --check (stdlib only, runner cell brand-check) fails when
the committed SVGs in docs/brand or the root favicon.svg differ from what this script generates.

The mark is an "iX" monogram on a navy tile: a white stem with an action-red diamond dot, and an X whose front
stroke is white and whose back stroke is illustration blue, cut where the strokes cross. Colours come from the
Dynacom system (DynacomSolutions/branding DESIGN.md): band-bg/band-bg-deep tile, band-ink glyphs, cta red dot,
brand-light/brand-mid blue. The Dynacom four-quadrant mark is not used or rebuilt here.
All shapes are polygons, so no font is needed and every renderer draws the same thing.
"""
import argparse, os, shutil, subprocess, sys

T, B = 226, 748  # cap top and baseline in icon units (the icon canvas is 1024)
STEM, XW, GAP = 112, 118, 90  # stem width, horizontal width of an X stroke, letter gap in the wordmark
CUT = 44  # width of the transparent cut around the front X stroke where it crosses the back stroke

RED = '<linearGradient id="red" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#f0525a"/><stop offset="1" stop-color="#cc2b31"/></linearGradient>'
BLUE = '<linearGradient id="blue" x1="1" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#5a8fd4"/><stop offset="1" stop-color="#2d65a8"/></linearGradient>'
INK = '<linearGradient id="ink" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffffff"/><stop offset="1" stop-color="#d6e0f2"/></linearGradient>'
TILE = '<linearGradient id="tile" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#16213a"/><stop offset="1" stop-color="#04080f"/></linearGradient>'
GLOWS = ('<radialGradient id="glow" cx="0.9" cy="0.08" r="0.6"><stop offset="0" stop-color="#e8414a" stop-opacity="0.13"/><stop offset="1" stop-color="#e8414a" stop-opacity="0"/></radialGradient>'
         '<radialGradient id="glow2" cx="0.15" cy="0.95" r="0.6"><stop offset="0" stop-color="#2d65a8" stop-opacity="0.25"/><stop offset="1" stop-color="#2d65a8" stop-opacity="0"/></radialGradient>')


def pts(p):
    return " ".join("%g,%g" % xy for xy in p)


def poly(p, fill):
    return '<polygon points="%s" fill="%s"/>' % (pts(p), fill)


def glyph_i(x, red, ink):
    c = x + STEM / 2
    return [poly([(c, T), (c + 74, 300), (c, 374), (c - 74, 300)], red), poly([(x, 420), (x + STEM, 420), (x + STEM, B), (x, B)], ink)]


def glyph_x(x, ink, blue, mid):
    """X of width 420 at x. The back stroke is masked so the gap around the front stroke is transparent on any ground."""
    back = [(x + 420 - XW, T), (x + 420, T), (x + XW, B), (x, B)]
    front = [(x, T), (x + XW, T), (x + 420, B), (x + 420 - XW, B)]
    return [
        '<mask id="cut%s" maskUnits="userSpaceOnUse" x="-2000" y="-2000" width="6000" height="6000">'
        '<rect x="-2000" y="-2000" width="6000" height="6000" fill="#fff"/>'
        '<polygon points="%s" fill="#000" stroke="#000" stroke-width="%d" stroke-linejoin="miter"/></mask>' % (mid, pts(front), CUT),
        '<polygon points="%s" fill="%s" mask="url(#cut%s)"/>' % (pts(back), blue, mid),
        poly(front, ink),
    ]


def monogram(dx, ink="url(#ink)"):
    """The iX of the icon, shifted by dx so the pair is centred on the 1024 tile."""
    return glyph_i(226 + dx, "url(#red)", ink) + glyph_x(396 + dx, ink, "url(#blue)", "m")


def wordmark(ink, mid="w"):
    out = glyph_i(0, "url(#red)", ink)
    x = STEM + GAP  # N
    out += [poly([(x, T), (x + STEM, T), (x + STEM, B), (x, B)], ink), poly([(x + 400 - STEM, T), (x + 400, T), (x + 400, B), (x + 400 - STEM, B)], ink),
            poly([(x, T), (x + XW, T), (x + 400, B), (x + 400 - XW, B)], ink)]
    x += 400 + GAP  # I
    out.append(poly([(x, T), (x + STEM, T), (x + STEM, B), (x, B)], ink))
    x += STEM + GAP  # X
    out += glyph_x(x, ink, "url(#blue)", mid)
    return out, x + 420


def icon(small=False):
    """App icon. small=True is the favicon variant: flat tile, no texture or rim, glyphs 16% larger."""
    body = ['<g clip-path="url(#sq)">', '<rect width="1024" height="1024" fill="url(#tile)"/>']
    if not small:
        body += ['<rect width="1024" height="1024" fill="url(#grid)"/>', '<rect width="1024" height="1024" fill="url(#glow)"/>', '<rect width="1024" height="1024" fill="url(#glow2)"/>']
    body.append("</g>")
    if not small:
        body.append('<rect x="6" y="6" width="1012" height="1012" rx="218" fill="none" stroke="#eaf0fb" stroke-opacity="0.08" stroke-width="12"/>')
    tf = "translate(512 512) scale(1.16) translate(-512 -487)" if small else "translate(0 25)"
    body += ['<g transform="%s">' % tf] + monogram(0) + ["</g>"]
    defs = [TILE, RED, BLUE, INK, '<clipPath id="sq"><rect width="1024" height="1024" rx="224"/></clipPath>']
    if not small:
        defs += [GLOWS, '<pattern id="grid" width="48" height="48" patternUnits="userSpaceOnUse" x="8" y="8"><circle cx="24" cy="24" r="2.4" fill="#eaf0fb" fill-opacity="0.07"/></pattern>']
    return svg("0 0 1024 1024", defs, body, title=True)


def svg(vb, defs, body, title=False, extra=""):
    t = '<title>iNIX</title>\n  ' if title else ""
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="%s"%s role="img" aria-label="iNIX">\n  %s<defs>\n    %s\n  </defs>\n  %s\n</svg>\n'
            % (vb, extra, t, "\n    ".join(defs), "\n  ".join(body)))


def wordmark_svg(ink):
    body, right = wordmark(ink)
    return svg("-18 %d %d %d" % (T, right + 18, B - T), [RED, BLUE], body, title=True)


def social():
    """1280x640 repository social preview: icon, wordmark and a one-line description."""
    inner = icon().split("\n", 1)[1].rsplit("</svg>", 1)[0].replace("<title>iNIX</title>", "").replace('role="img"', "")
    wm, right = wordmark("#eaf0fb", "s")
    body = ['<rect width="1280" height="640" fill="url(#tile)"/>', '<rect width="1280" height="640" fill="url(#cgrid)"/>',
            '<rect width="1280" height="640" fill="url(#glow)"/>', '<rect width="1280" height="640" fill="url(#glow2)"/>',
            '<svg x="110" y="160" width="320" height="320" viewBox="0 0 1024 1024">%s</svg>' % inner,
            '<g transform="translate(522 190) scale(0.34) translate(18 -%d)">' % T] + wm + ["</g>",
            '<text x="522" y="420" font-family="JetBrainsMono NF, JetBrains Mono, monospace" font-size="36" fill="#eaf0fb">Apple apps, built on Linux.</text>',
            '<text x="522" y="476" font-family="JetBrainsMono NF, JetBrains Mono, monospace" font-size="30" fill="#8a9ab8"><tspan fill="#e8414a">$</tspan> inix build</text>']
    defs = [TILE, GLOWS, RED, BLUE, '<pattern id="cgrid" width="40" height="40" patternUnits="userSpaceOnUse"><circle cx="20" cy="20" r="2" fill="#eaf0fb" fill-opacity="0.07"/></pattern>']
    return svg("0 0 1280 640", defs, body, extra=' width="1280" height="640"')


SOURCES = {"inix-icon.svg": lambda: icon(), "inix-icon-small.svg": lambda: icon(small=True),
           "inix-wordmark.svg": lambda: wordmark_svg("#0d1526"), "inix-wordmark-reversed.svg": lambda: wordmark_svg("#eaf0fb"),
           "inix-social.svg": social}
PNG_SIZES = (1024, 512, 256, 180, 128, 64)  # from inix-icon.svg; 48, 32 and 16 come from the small variant


def render(out):
    for tool in ("resvg", "magick"):
        if not shutil.which(tool): sys.exit(tool + " is not on PATH")
    run = lambda *a: subprocess.run(a, check=True)
    os.makedirs(os.path.join(out, "png"), exist_ok=True)
    for n in PNG_SIZES:
        run("resvg", "-w", str(n), "-h", str(n), os.path.join(out, "inix-icon.svg"), os.path.join(out, "png", "inix-icon-%d.png" % n))
    for n in (48, 32, 16):
        run("resvg", "-w", str(n), "-h", str(n), os.path.join(out, "inix-icon-small.svg"), os.path.join(out, "png", "inix-icon-%d.png" % n))
    run("magick", *[os.path.join(out, "png", "inix-icon-%d.png" % n) for n in (16, 32, 48)], os.path.join(out, "favicon.ico"))
    run("resvg", "-w", "1280", "-h", "640", os.path.join(out, "inix-social.svg"), os.path.join(out, "inix-social.png"))
    run("resvg", "-w", "1200", os.path.join(out, "inix-wordmark.svg"), os.path.join(out, "png", "inix-wordmark.png"))
    run("resvg", "-w", "1200", os.path.join(out, "inix-wordmark-reversed.svg"), os.path.join(out, "png", "inix-wordmark-reversed.png"))
    for p in sorted(os.listdir(os.path.join(out, "png"))):  # strip timestamps so re-renders are byte-stable
        f = os.path.join(out, "png", p); run("magick", f, "-strip", "-define", "png:exclude-chunks=date,time", f)


def check(out):
    """0 when every committed source equals the generated one; also negative-tests itself on a changed copy."""
    root = os.path.join(out, "..", "..")
    want = {os.path.join(out, n): make() for n, make in SOURCES.items()}
    want[os.path.join(root, "favicon.svg")] = want[os.path.join(out, "inix-icon-small.svg")]
    bad = [os.path.relpath(p, root) for p, w in want.items() if not os.path.exists(p) or open(p).read() != w]
    for p in bad: print("brand asset out of date, run scripts/brand/make_brand.py --render: " + p, file=sys.stderr)
    for n in ("favicon.ico", "inix-social.png") + tuple("png/inix-icon-%d.png" % n for n in PNG_SIZES + (48, 32, 16)):
        if not os.path.exists(os.path.join(out, n)): bad.append(n); print("missing rendered asset: " + n, file=sys.stderr)
    assert icon() != icon().replace("#cc2b31", "#cc2b32"), "check cannot see a colour change"  # deliberate difference must be visible
    if not bad: print("brand-check: %d sources match the generator, rendered sizes present" % len(want))
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "docs", "brand"))
    ap.add_argument("--render", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if a.check: sys.exit(check(a.out))
    os.makedirs(a.out, exist_ok=True)
    for name, make in SOURCES.items():
        open(os.path.join(a.out, name), "w").write(make())
    if a.render: render(a.out)


if __name__ == "__main__":
    main()
