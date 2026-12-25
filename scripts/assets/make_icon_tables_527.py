#!/usr/bin/env python3
"""4.INIX-527: the 256-level colour table of actool's layerless light picture, from the probe_527.py levels runs.
  make_icon_tables_527.py LOG26... -- LOG27... [OUT]      LOG: job logs of the icon527 runs (`levels LO HI`, one LEVEL line per grey fill); several logs per version merge
Writes icon_levels_527.bin: per version a zlib block holding, for each of the 256 fills, the picture's pixels at the band of icon_tables_509.bin, per pixel as the 256 differences between consecutive levels (xz).
iconcar.render then takes, per channel, the table of that channel's value (exact for grey fills, and for the colours where the channels do not interact)."""
import base64, lzma, os, re, struct, sys, zlib
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)

def read(logs):
    P = {}
    for p in logs:
        for ln in open(p, errors="replace"):
            m = re.search(r"LEVEL (\d+) (?:(\d+) (\d+) )?(\S+)\s*$", ln)
            if m: P.setdefault(int(m.group(1)), {})[int(m.group(2) or 0)] = (int(m.group(3) or 1), m.group(4))  # old logs: one line per level
    return {g: zlib.decompress(base64.b64decode("".join(c for _, (n, c) in sorted(d.items())))) for g, d in P.items() if len(d) == next(iter(d.values()))[0]}

def main(a):
    out = os.path.join(HERE, "icon_levels_527.bin"); i = a.index("--"); sets = {26: a[:i], 27: a[i + 1:]}
    if sets[27] and sets[27][-1].endswith(".bin"): out = sets[27].pop()
    blob = b"ICL5"
    for v in (26, 27):
        if not sets[v]: continue
        L = read(sets[v]); miss = [g for g in range(256) if g not in L]
        if miss: sys.exit(f"mode {v}: missing levels {miss[:10]}... ({len(miss)})")
        n = len(L[0]); rows = [bytearray(256) for _ in range(n)]  # pixel-major: per pixel the 256 differences between consecutive fill levels (mod 256); the value at level c is their sum up to c
        for g in range(256):
            prev = L[g - 1] if g else bytes(n)
            for k in range(n): rows[k][g] = (L[g][k] - prev[k]) & 255
        z = lzma.compress(b"".join(rows), preset=9)
        blob += struct.pack("<III", v, n, len(z)) + z
    open(out, "wb").write(blob); print(out, len(blob))

if __name__ == "__main__":
    if "--" not in sys.argv: sys.exit(__doc__)
    main(sys.argv[1:])
