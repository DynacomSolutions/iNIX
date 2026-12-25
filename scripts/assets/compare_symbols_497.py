#!/usr/bin/env python3
"""4.INIX-497: compare the Xcode 27 symbol files (examples/asset-oracle-xcode27/symbols) with the Xcode 26.0 oracle (examples/symbols-oracle/oracle). Python 3.9 standard library only.
Prints, for asset symbol files, the count byte-equal, equal as a set of lines (only the order differs) and different; for string symbol files byte-equal, equal after dropping the new `nonisolated` keywords (private lets and the extension), different."""
import glob, os, sys
R, O = "examples/asset-oracle-xcode27/symbols", "examples/symbols-oracle/oracle"
rd = lambda p: open(p, "rb").read()
def asset():
    out = {"same": [], "order": [], "diff": []}
    for f in sorted(glob.glob(O + "/sym/*.extno.swift")):
        n = os.path.basename(f)[:-len(".extno.swift")]; m = n[len("probe2-"):] if n.startswith("probe2-") else ("names-ios17" if n == "names" else n)
        c = next((x + "/GeneratedAssetSymbols.swift" for x in (f"{R}/sym/{m}-extno", f"{R}/sym/{m}") if os.path.exists(x + "/GeneratedAssetSymbols.swift")), None)
        if not c: out.setdefault("missing", []).append(n); continue
        a, b = rd(f), rd(c); out["same" if a == b else "order" if sorted(a.split(b"\n")) == sorted(b.split(b"\n")) else "diff"].append(n)
    return out
def strings():
    out = {"same": [], "nonisolated": [], "diff": []}
    for f in sorted(glob.glob(O + "/str/*.swift")):
        n = os.path.basename(f)[:-6]; g = glob.glob(f"{R}/str/{n}/GeneratedStringSymbols_*.swift")
        if not g: out.setdefault("missing", []).append(n); continue
        a, b = rd(f), rd(g[0]); out["same" if a == b else "nonisolated" if a == b.replace(b"private nonisolated let", b"private let").replace(b"\nnonisolated extension ", b"\nextension ") else "diff"].append(n)
    return out
if __name__ == "__main__":
    bad = 0
    for k, v in (("asset", asset()), ("string", strings())):
        print(k, {x: (len(y), y if x in ("order", "diff", "missing") else "") for x, y in v.items()}); bad += len(v["diff"]) + len(v.get("missing", []))
    sys.exit(1 if bad else 0)  # 9.INIX-585 (offline CI cell assets-symbols497): a differing or missing file fails; line order and `nonisolated` are the known Xcode 27 changes
