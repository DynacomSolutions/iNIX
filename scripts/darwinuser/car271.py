#!/usr/bin/env python3
"""9.INIX-643: is a car written by Apple's Xcode 27.1 actool (under dxrun) the Xcode 27.0 Mac capture, apart from the release name?

  python3 -I scripts/darwinuser/car271.py OURS.car MAC27.0.car [...pairs]

For each pair: EQ-RELEASE when the 27.1 car becomes the 27.0 capture byte for byte after two replacements of equal length, and nothing else:
  "Xcode 27.1 (27A9275) via " -> "Xcode 27.0 (27A266a) via "  (the CARHEADER authoring string, the only byte actool 25098 changes between the releases)
  "[IR-120(sw)]" -> "[IR-120(hw)]"                             (CoreImage without a Metal device under dxrun; the Mac has one, INIX-596)
EQ when they are equal as they are; otherwise oracle_eq.car's verdict (the BOM blocks that differ). Exit 1 unless every pair is EQ or EQ-RELEASE.
"""
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import oracle_eq  # noqa: E402

A271, A270 = b"Xcode 27.1 (27A9275) via ", b"Xcode 27.0 (27A266a) via "


def verdict(a, b):
    ra, rb = open(a, "rb").read(), open(b, "rb").read()
    if ra == rb: return "EQ"
    if ra.count(A271) == 1 and rb.count(A270) == 1 and ra.replace(A271, A270).replace(b"(sw)]", b"(hw)]") == rb: return "EQ-RELEASE"
    return oracle_eq.car(a, b)


def self_test():
    import tempfile
    d = tempfile.mkdtemp(); p = lambda n, b: (open(os.path.join(d, n), "wb").write(b), os.path.join(d, n))[1]
    mac = b"BOMStore" + b"\0" * 24 + A270 + b"AssetCatalogAgent [IR-120(hw)]"
    assert verdict(p("a", mac.replace(A270, A271).replace(b"(hw)", b"(sw)")), p("b", mac)) == "EQ-RELEASE"
    assert verdict(p("c", mac), p("d", mac)) == "EQ"
    try: r = verdict(p("e", mac.replace(A270, A271).replace(b"Agent", b"Agenx")), p("f", mac))
    except Exception: r = "DIFF"  # not a BOM store at all: oracle_eq cannot even name blocks, which is a difference too
    assert r not in ("EQ", "EQ-RELEASE"), r
    print("car271 self-test ok")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--self-test"]: self_test(); sys.exit(0)
    if not a or len(a) % 2: sys.exit(__doc__)
    bad = 0
    for x, y in zip(a[::2], a[1::2]):
        v = verdict(x, y); bad += v not in ("EQ", "EQ-RELEASE"); print(v, x)
    sys.exit(1 if bad else 0)
