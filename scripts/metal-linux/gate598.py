#!/usr/bin/env python3
"""4.INIX-598 gate: compare a Linux run of metalrun598 with the Mac capture, byte for byte.

  python3 -I scripts/metal-linux/gate598.py MAC.log LINUX.log [--ref-mesh]

MAC.log is the log of scripts/metal-linux/capture598.sh (or the part between its `598 BEGIN capture` and `598 END capture` markers); LINUX.log is metalrun598's stdout. Every CASE of the
Mac run must exist in the Linux run with the same bytes. Mesh and object cases have no Mac result (the macOS VM's GPU crashes on mesh draws, 4.INIX-533), so they compare with
render.vtx+frag.meshtri, the same triangle through a vertex pipeline, as drawn by the Mac. Prints one line per case and a summary; exits 1 on any mismatch or missing case.

One documented exception: Metal's fast-math float divide is not correctly rounded on Apple GPUs (it was within 1 ULP of the exact quotient in the Mac capture, and Metal allows
2.5 ULP), and its rounding could not be reproduced. Cases in ULP_CASES are reported as WITHIN-ULP, not counted as different, when every differing float is within that many ULP.
"""
import re, struct, sys

ULP_CASES = {"wide.div_arrays": 1}


def cases(path):
    out = {}
    for line in open(path, errors="replace"):
        m = re.search(r"HEX (\S+) ([0-9a-f]+)\s*$", line)
        if m: out[m.group(1)] = bytes.fromhex(m.group(2))
    return out


def skip_cases(path):
    out = {}
    for line in open(path, errors="replace"):
        m = re.search(r"^SKIP (\S+)\s*(.*)$", line.rstrip("\n"))
        if m: out[m.group(1)] = m.group(2).strip() or "skipped"
    return out


def describe(a, b, name):
    if len(a) != len(b): return f"size {len(a)} != {len(b)}"
    bad = [i for i in range(len(a)) if a[i] != b[i]]
    px = 4
    ws = len({i // px for i in bad})
    i = bad[0]
    return f"{len(bad)} bytes differ in {ws} words/pixels; first at byte {i}: {a[i:i + 4].hex()} (Mac) vs {b[i:i + 4].hex()} (Linux)"


def ulps(a, b):
    """Largest distance in units in the last place between the float32 words of a and b (same-sign finite values)."""
    worst = 0
    for x, y in zip(struct.iter_unpack("<i", a), struct.iter_unpack("<i", b)):
        if (x[0] < 0) != (y[0] < 0): return 1 << 31
        worst = max(worst, abs(x[0] - y[0]))
    return worst


def main(argv):
    mac, lin, skips = cases(argv[1]), cases(argv[2]), skip_cases(argv[2])
    if not mac: print("no Mac cases in", argv[1]); return 2
    ok = bad = within = skipped = 0
    for name in sorted(mac):
        if name not in lin:
            if name in skips:
                skipped += 1; print(f"SKIPPED {name}: {skips[name]}")
            else:
                print(f"MISSING {name}"); bad += 1
            continue
        if mac[name] == lin[name]: ok += 1; print(f"SAME {name} ({len(mac[name])} bytes)")
        elif name in ULP_CASES and len(mac[name]) == len(lin[name]) and ulps(mac[name], lin[name]) <= ULP_CASES[name]:
            within += 1; print(f"WITHIN-ULP {name}: {describe(mac[name], lin[name], name)}; at most {ulps(mac[name], lin[name])} ULP")
        else: bad += 1; print(f"DIFF {name}: {describe(mac[name], lin[name], name)}")
    ref = mac.get("render.vtx+frag.meshtri")
    for name in sorted(lin):
        if not name.startswith(("mesh.", "object.")): continue
        if ref is None: print(f"NOREF {name}"); bad += 1; continue
        if lin[name] == ref: ok += 1; print(f"SAME-AS-VERTEX-TRIANGLE {name} ({len(ref)} bytes)")
        else: bad += 1; print(f"DIFF {name}: {describe(ref, lin[name], name)}")
    if ok + within == 0:
        print("MISSING no cases executed"); bad += 1
    print(f"gate598: {ok} same, {within} within the documented ULP bound, {skipped} skipped, {bad} different or missing, {len(mac)} Mac cases")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
