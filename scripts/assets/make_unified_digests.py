#!/usr/bin/env python3
"""Makes the measured data of the unified car writer from Apple's actool, used as a black box (mo-u65lcr): the EXPECTED digests of selftest_unified.py and the TABLES of syscolours.py.

  make_unified_digests.py run OUT [CASE...] [--actool COMMAND]   compiles the catalogues into OUT/CASE (default command: xcrun actool)
  make_unified_digests.py digests OUT                            prints the EXPECTED lines
  make_unified_digests.py colours OUT                            prints the colour rows that differ from syscolours.py, and the number that agree

The cases are those of selftest_unified.py and colours-PLATFORM: one colour set for each name of syscolours.py, each platform word and each appearance. The inputs are made here and in selftest_unified.py; no file of Apple's is
read or kept. OUT/CASE holds car/Assets.car, partial.plist, log.txt (stdout) and rc (the exit code)."""
import json, os, shlex, struct, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); sys.dont_write_bytecode = True
import car as C, selftest_unified as T, syscolours as X
WORDS = {"ios": ("universal", "ios", "osx"), "mac": ("universal", "ios", "osx"), "tv": ("universal", "tvos"), "watch": ("universal", "watchos"), "vision": ("universal", "xros")}  # the platform words a colour names its table with
DARK, LIGHT, HIGH = ({"appearance": a, "value": v} for a, v in (("luminosity", "dark"), ("luminosity", "light"), ("contrast", "high")))
QUIET = ["--output-format", "human-readable-text", "--notices", "--warnings", "--errors"]

def names(): return sorted({n for p in X.TABLES for n in X.rows(p)} | {n for v in X.MISSING.values() for n in v.split()})
def system_colours(plat):
    return {f"{w}-{n}.colorset/Contents.json": T.js({"info": T.INFO, "colors": [{"idiom": "universal", "color": {"platform": w, "reference": n + "Color"}, **({"appearances": a} if a else {})} for a in ([], [DARK], [HIGH], [DARK, HIGH], [LIGHT])]}) for w in WORDS[plat] for n in names()}

def cases(): return {**{f"{k}-{p}": (make, k, p) for k, (make, plats) in T.CATALOGUES.items() for p in plats}, **{f"syscolours-{p}": (lambda p=p: system_colours(p), "syscolours", p) for p in WORDS}}

def run(out, wanted, tool):
    for name, (make, kind, plat) in cases().items():
        if wanted and name not in wanted: continue
        d = os.path.join(os.path.abspath(out), name); cat = T.write(os.path.join(d, "in", kind + ".xcassets"), make()); os.makedirs(os.path.join(d, "car"), exist_ok=True)
        with open(os.path.join(d, "log.txt"), "wb") as log, open(os.path.join(d, "err.txt"), "wb") as err:
            rc = subprocess.run([*tool, "--compile", os.path.join(d, "car"), *T.arguments(kind, plat), *T.symbolfiles(kind, os.path.join(d, "car")), "--output-partial-info-plist", os.path.join(d, "partial.plist"), *QUIET, cat], stdin=subprocess.DEVNULL, stdout=log, stderr=err).returncode
        with open(os.path.join(d, "rc"), "w") as f: f.write(str(rc))
        print(name, "exit", rc, flush=True)

def read(path):
    try:
        with open(path, "rb") as f: return f.read()
    except FileNotFoundError: return None

def digests(out):
    for name, (_, kind, plat) in cases().items():
        d = os.path.join(os.path.abspath(out), name); rc = read(os.path.join(d, "rc"))
        if rc is None or kind == "syscolours": continue
        data = read(os.path.join(d, "car", "Assets.car")); b = C.Bom(data) if data else None; order = tuple(struct.unpack("<H", b.block(v)[:2])[0] for _, v in sorted(b.tree("APPEARANCEKEYS"))) if b and "APPEARANCEKEYS" in b.vars else None
        rest = T.rest(int(rc), read(os.path.join(d, "partial.plist")), read(os.path.join(d, "log.txt")).decode(), os.path.join(d, "in", kind + ".xcassets"), os.path.join(d, "car", ""), os.path.join(d, "partial.plist"),
                      loose={n: read(os.path.join(d, "car", n)) for n in os.listdir(os.path.join(d, "car")) if n != "Assets.car"})
        got = (T.sha(T.normal(data))[:16] if data else None, T.sha(rest)[:16], order); old = T.EXPECTED.get(name) or (None, None, None)
        print(f'"{name}": {got!r},', "" if old == got else "# another random order of the appearance values, and so another digest of the car" if old[1] == got[1] and old[2] != order else "# not the committed line")

def stored(data):
    """{(set name, appearance): (colour space, components)} of a car."""
    b = C.Bom(data); keys = b.block(b.vars["KEYFORMAT"]); n, = struct.unpack("<I", keys[8:12]); at = struct.unpack(f"<{n}I", keys[12:12 + 4 * n]); sets, out = {}, {}
    for k, v in b.tree("FACETKEYS"): h = b.block(v); h = struct.unpack(f"<{len(h) // 2}H", h); sets[dict(zip(h[3::2], h[4::2])).get(17)] = b.block(k).decode()
    for k, v in b.tree("RENDITIONS"):
        key = dict(zip(at, struct.unpack(f"<{n}H", b.block(k)[:2 * n]))); d = b.block(v); size, = struct.unpack("<I", d[168:172]); d = d[184 + size:]
        if d[:4] == b"RLOC": space, m = struct.unpack("<II", d[8:16]); out[sets[key[17]], key.get(7, 0)] = (space & 255, struct.unpack(f"<{m}d", d[16:16 + 8 * m]))
    return out

def colours(out):
    same = other = 0
    for plat in WORDS:
        data = read(os.path.join(out, f"syscolours-{plat}", "car", "Assets.car"))
        for (name, ap), got in sorted(stored(data).items()) if data else ():
            word, _, n = name.partition("-"); want = X.find(plat, word, n + "Color", ap); same += got == want; other += got != want
            if got != want: print(plat, word, n, "appearance", ap, "actool:", got, "syscolours.py:", want)
    print(f"{same} colours agree, {other} differ"); return 1 if other or not same else 0

def main(a):
    tool = ["xcrun", "actool"]
    if "--actool" in a: i = a.index("--actool"); tool = shlex.split(a[i + 1]); del a[i:i + 2]
    if len(a) < 2 or a[0] not in ("run", "digests", "colours"): sys.exit(__doc__)
    return run(a[1], a[2:], tool) if a[0] == "run" else digests(a[1]) if a[0] == "digests" else colours(a[1])

if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
