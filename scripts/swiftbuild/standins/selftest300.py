#!/usr/bin/env python3 -I
"""Offline self-test of constraints.py against Apple's `codesign --enforce-constraint-validity` (3.INIX-300). Every case of constraint-oracle.json (captured on mac-vm-apple by
scripts/signing/vm_codesign_constraints.sh) must be accepted or refused by constraints.validate() as Apple did, for the launch and the library category. With INIX_RCODESIGN set,
the DER blob the stand-in writes for every accepted self constraint must equal Apple's byte for byte.

  python3 -I scripts/swiftbuild/standins/selftest300.py
"""
import json, os, plistlib, subprocess, struct, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [HERE, os.path.join(HERE, "../../signing")]
import constraints, constraint_cases as C


def macho():
    """arm64 executable with __TEXT (one section) and __LINKEDIT, the least rcodesign 0.29.0 will sign (same as selftest166.py)."""
    seg = lambda n, va, fo, fs, sec=b"": struct.pack("<2I16s4Q4I", 0x19, 72 + len(sec), n, va, 0x4000, fo, fs, 7 if n == b"__TEXT" else 1, 5 if n == b"__TEXT" else 1, len(sec) // 80, 0) + sec
    sec = struct.pack("<16s16s2Q8I", b"__text", b"__TEXT", 0x3000, 4, 0x3000, 2, 0, 0, 0x80000400, 0, 0, 0)
    body = seg(b"__TEXT", 0, 0, 0x4000, sec) + seg(b"__LINKEDIT", 0x4000, 0x4000, 0x100) + struct.pack("<6I", 0x32, 24, 1, 27 << 16, 27 << 16, 0)
    h = struct.pack("<8I", 0xfeedfacf, 0x100000C, 0, 2, 3, len(body), 0, 0) + body
    return h + b"\0" * (0x4100 - len(h))


ev = json.load(open(os.path.join(HERE, "constraint-oracle.json"))); allc = {**C.CASES, **C.PROBES}
fails = []; n = 0
data = lambda d: bytes.fromhex(d["$data"]) if list(d) == ["$data"] else d
for name, v in ev["cases"].items():  # cases a404:N (3.INIX-404, constraint_oracle.py --probes) carry their plist as JSON, bytes as {"$data": hex}
    if "plist" in v: allc[name] = json.loads(v["plist"], object_hook=data)
for name, v in ev["cases"].items():
    if name not in allc: fails.append(f"{name}: in the oracle but not in constraint_cases.py"); continue
    for cat in ("launch", "library"):
        if cat not in v: continue
        n += 1; apple = v[cat]["ok"]
        try: constraints.validate(allc[name], cat); mine = True
        except constraints.Invalid as e: mine = False; why = str(e)
        if mine != apple: fails.append(f"{name} {cat}: Apple {'accepts' if apple else 'refuses'} ({v[cat].get('error', '')}: {v[cat].get('context', '')}), stand-in {'accepts' if mine else 'refuses: ' + why}")
print(f"{n} verdicts compared ({sum(1 for k in ev['cases'] if k.startswith('a404:'))} probe plists of 3.INIX-404), {len(fails)} differ")
for f in fails: print("FAIL " + f)
ders = [(n, v["der"]) for n, v in ev["cases"].items() if "der" in v and n in C.CASES]
bad_der = [n for n, h in ders if constraints.der(C.CASES[n]).hex() != h]  # the DER written here, with no rcodesign, against Apple's blob (3.INIX-394)
print(f"{len(ders) - len(bad_der)} of {len(ders)} DER blobs written by constraints.der() equal Apple's")
fails += [f"{n}: constraints.der() differs from Apple's blob" for n in bad_der]
for bad, want in (([1], "root must be a dictionary"), ({"entitlements": {"$query": [[0]]}}, "Success"), ({"entitlements": {"$query": [["a", 1]]}}, "Unexpected Type")):
    try: constraints.validate(bad, "launch"); fails.append(f"accepted {bad!r}")
    except constraints.Invalid as e: assert want in str(e), (bad, e); print(f"ok   refuses {bad!r}")
rc = os.environ.get("INIX_RCODESIGN")
if rc:  # the DER the stand-in's rcodesign call writes, against Apple's
    sys.path.insert(0, HERE); import codesign
    m = macho(); same = tested = 0
    with tempfile.TemporaryDirectory(prefix="inix-300-") as t:
        for name, v in ev["cases"].items():
            if "der" not in v or name not in C.CASES: continue
            try: constraints.validate(C.CASES[name], "launch")
            except constraints.Invalid: continue
            p, f = f"{t}/p.plist", f"{t}/f"; plistlib.dump(C.CASES[name], open(p, "wb")); open(f, "wb").write(m)
            r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "codesign.py"), "-s", "-", "--launch-constraint-self", p, f], capture_output=True, text=True, env={**os.environ, "INIX_RCODESIGN": rc})
            if r.returncode: fails.append(f"{name}: stand-in refused a plist Apple and constraints.py accept: {r.stderr.strip()[:100]}"); continue
            got = codesign.blobs(subprocess.run([rc, "extract", "signature-raw", f], capture_output=True).stdout).get(8)
            tested += 1
            if got is None or got.hex() != v["der"]: fails.append(f"{name}: DER differs from Apple's ({got.hex()[:60] if got else None} vs {v['der'][:60]})")
            else: same += 1
    print(f"{same} of {tested} DER blobs equal Apple's")
sys.exit(1 if fails else 0)
