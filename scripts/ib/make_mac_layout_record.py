#!/usr/bin/env python3
"""Writes scripts/ib/mac_layout_record.json: the SHA-256 digests of what ibtool wrote for the documents of examples/ib-fixtures/mac-layout-hmukin at three deployment targets.
python3 -I scripts/ib/make_mac_layout_record.py REAL_DIR   REAL_DIR/NAME-14, NAME-15 and NAME-26 hold Doc.nib or Doc.storyboardc (Xcode 27.0, target device mac, module IBFixtures).
Each run gets a state too: "equal" (our compiler writes the same bytes), "refused" (it refuses the document) or "open" (it writes other bytes: a known gap, or a choice that is random in ibtool)."""
import hashlib, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import selftest_mac_layout as T


def files(d):
    """{file: digest} of one run"""
    if os.path.exists(os.path.join(d, "Doc.nib")): return {"Doc.nib": digest(os.path.join(d, "Doc.nib"))}
    d = os.path.join(d, "Doc.storyboardc"); return {f: digest(os.path.join(d, f)) for f in sorted(os.listdir(d))}


def digest(path):
    with open(path, "rb") as f: return hashlib.sha256(f.read()).hexdigest()


if __name__ == "__main__":
    runs = {}
    for name in T.documents():
        for target in T.TARGETS:
            key = f"{os.path.splitext(name)[0]}-{target}"; ref = files(os.path.join(sys.argv[1], key)); got = T.compiled(name, target)
            runs[key] = {"state": "refused" if got is None else "equal" if got == ref else "open", "files": ref}
    with open(T.RECORD, "w", encoding="utf-8") as f: json.dump({"tool": "ibtool 27.0", "module": "IBFixtures", "runs": runs}, f, indent=1, sort_keys=True); f.write("\n")
    print({s: sum(r["state"] == s for r in runs.values()) for s in ("equal", "refused", "open")})
