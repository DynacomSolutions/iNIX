#!/usr/bin/env python3
"""10.INIX-521: SDK headers, TBDs and Swift interfaces as a per-unit fingerprint, and the drift between two of them.

  python3 -I scripts/intake/sdkdrift.py fingerprint SDKS_DIR OUT.json[.gz]     SDKS_DIR = <Platform>.platform/Developer/SDKs/... (the lazy_xcode.py layout)
  python3 -I scripts/intake/sdkdrift.py compare BASE.json[.gz] CAND.json[.gz]
  python3 -I scripts/intake/sdkdrift.py --self-test

A unit is one framework, one usr/include or usr/lib folder, or a top-level folder of an SDK. For each unit and file class (headers, tbd, swiftinterface, settings) the
fingerprint keeps a count and a 16-hex digest over the sorted relative paths and content hashes (a symlink by its target). Units name what changed; the committed
baseline stays small enough to review (baselines/).
"""
import gzip, hashlib, json, os, sys

CLASSES = {".h": "headers", ".hpp": "headers", ".hh": "headers", ".modulemap": "headers", ".apinotes": "headers", ".tbd": "tbd", ".swiftinterface": "swiftinterface",
           ".plist": "settings", ".json": "settings"}
KEEP_NAMES = {"SDKSettings.plist", "SDKSettings.json"}


def unit_of(rel):
    p = rel.split("/")
    for i, x in enumerate(p):
        if x.endswith(".framework") and i + 1 < len(p):
            return "/".join(p[max(0, i - 1):i + 1])  # System/Library/Frameworks/UIKit.framework -> Frameworks/UIKit.framework
    if len(p) > 2 and p[0] == "usr":
        return "/".join(p[:3]) if p[1] == "include" else "usr/" + p[1]
    return p[0]


def fingerprint(root):
    """{sdk dir name: {unit: {class: [count, digest]}}} for every *.sdk under root (not following symlinked folders)."""
    out = {}
    for d, ds, fs in os.walk(root):
        if not d.endswith(".sdk") or os.path.islink(d):
            continue
        ds[:] = []; sdk = os.path.basename(d); units = {}; hs = {}
        for dd, dds, ff in os.walk(d):
            for x in ff + [y for y in dds if os.path.islink(os.path.join(dd, y))]:
                fp = os.path.join(dd, x); rel = os.path.relpath(fp, d)
                ext = os.path.splitext(x)[1]
                cls = "settings" if x in KEEP_NAMES else (CLASSES.get(ext) if ext not in (".plist", ".json") else None)
                if not cls:
                    continue
                h = b"L" + os.readlink(fp).encode() if os.path.islink(fp) else hashlib.sha256(open(fp, "rb").read()).digest()
                hs.setdefault((unit_of(rel), cls), []).append((rel, h))
        for (u, cls), items in hs.items():
            m = hashlib.sha256()
            for rel, h in sorted(items):
                m.update(rel.encode() + b"\0" + h + b"\n")
            units.setdefault(u, {})[cls] = [len(items), m.hexdigest()[:16]]
        out[sdk] = units
    return out


def compare(base, cand):
    """Drift per SDK: units added, removed, changed per class; file counts."""
    rep = {}
    for sdk in sorted(set(base) | set(cand)):
        if sdk not in base or sdk not in cand:
            rep[sdk] = {"status": "added" if sdk not in base else "removed"}; continue
        b, c = base[sdk], cand[sdk]
        ch = {u: {k: [b[u].get(k), c[u].get(k)] for k in sorted(set(b[u]) | set(c[u])) if b[u].get(k) != c[u].get(k)} for u in sorted(set(b) & set(c)) if b[u] != c[u]}
        rep[sdk] = {"status": "drift" if (set(b) ^ set(c) or ch) else "same", "units": len(c), "units_added": sorted(set(c) - set(b)), "units_removed": sorted(set(b) - set(c)), "units_changed": ch}
    return rep


def load(p):
    return json.load(gzip.open(p, "rt") if p.endswith(".gz") else open(p))


def save(p, o):
    b = json.dumps(o, sort_keys=True, separators=(",", ":")).encode()
    with open(p, "wb") as f:
        f.write(gzip.compress(b, 9, mtime=0) if p.endswith(".gz") else b)


def self_test():
    import tempfile
    t = tempfile.mkdtemp(); sdk = f"{t}/iPhoneOS.platform/Developer/SDKs/X.sdk"
    for rel, data in (("System/Library/Frameworks/UIKit.framework/Headers/UIView.h", b"a"), ("System/Library/Frameworks/UIKit.framework/UIKit.tbd", b"t"),
                      ("usr/include/c/stdio.h", b"s"), ("usr/lib/libc.tbd", b"l"), ("SDKSettings.json", b"{}"), ("README", b"x")):
        os.makedirs(os.path.dirname(f"{sdk}/{rel}"), exist_ok=True); open(f"{sdk}/{rel}", "wb").write(data)
    a = fingerprint(t); assert list(a) == ["X.sdk"] and set(a["X.sdk"]) == {"Frameworks/UIKit.framework", "usr/include/c", "usr/lib", "SDKSettings.json"}, a
    assert a["X.sdk"]["Frameworks/UIKit.framework"] == {"headers": [1, a["X.sdk"]["Frameworks/UIKit.framework"]["headers"][1]], "tbd": a["X.sdk"]["Frameworks/UIKit.framework"]["tbd"]}
    assert compare(a, fingerprint(t))["X.sdk"]["status"] == "same"
    open(f"{sdk}/usr/include/c/stdio.h", "wb").write(b"S"); open(f"{sdk}/usr/include/c/new.h", "wb").write(b"n")
    r = compare(a, fingerprint(t))["X.sdk"]; assert r["status"] == "drift" and list(r["units_changed"]) == ["usr/include/c"], r
    p = t + "/f.json.gz"; save(p, a); assert load(p) == a
    print("sdkdrift self-test ok")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--self-test"]: self_test()
    elif a[:1] == ["fingerprint"] and len(a) == 3: save(a[2], fingerprint(a[1]))
    elif a[:1] == ["compare"] and len(a) == 3: print(json.dumps(compare(load(a[1]), load(a[2])), indent=1))
    else: sys.exit(__doc__)
