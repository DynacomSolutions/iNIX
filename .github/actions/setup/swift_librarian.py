#!/usr/bin/env python3
"""10.INIX-798: the Darwin Swift SDK bundle's librarian is libtool (python3 -I swift_librarian.py BUNDLE LLVM_BIN | --self-test).

SwiftPM gives a librarian whose path ends in "libtool" libtool's arguments (-static -o OUT @filelist), as Xcode's SwiftPM does on the Mac.
It gives any other name ar's arguments (crs OUT @filelist), which llvm-libtool-darwin refuses ("-static option: must be specified").
So toolset/bin/libtool links to LLVM_BIN/llvm-libtool-darwin and toolset.json names "libtool". toolset/bin/llvm-lib and toolset-swb.json stay as they are:
the ld64 trampoline and Swift Build call `llvm-lib -static ...` directly. The change is idempotent. It is not in scripts/ci/darwin_bundle.py (from 10.INIX-938 the xcode-inputs key no longer hashes that file, so the change could move there).
"""
import json, os, plistlib, sys, tempfile


def apply(bundle, llvm_bin):
    src = os.path.join(os.path.abspath(llvm_bin), "llvm-libtool-darwin"); ts = os.path.join(bundle, "toolset.json"); lk = os.path.join(bundle, "toolset/bin/libtool")
    if not os.path.exists(src): raise SystemExit(f"swift_librarian: {src} is missing")
    if not os.path.isfile(ts): raise SystemExit(f"swift_librarian: {ts} is missing")
    if not os.path.islink(lk) or os.readlink(lk) != src:
        tmp = f"{lk}.{os.getpid()}.new"
        if os.path.lexists(tmp): os.unlink(tmp)
        os.symlink(src, tmp); os.replace(tmp, lk)
    o = json.load(open(ts))
    if o.get("librarian", {}).get("path") != "libtool":
        o.setdefault("librarian", {})["path"] = "libtool"; tmp = f"{ts}.{os.getpid()}.new"
        with open(tmp, "w") as f: f.write(json.dumps(o, indent=1))
        os.replace(tmp, ts)


def self_test():
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../../scripts/ci"))  # the repo root is three folders above this file
    import darwin_bundle as db
    with tempfile.TemporaryDirectory() as t:
        dl = os.path.join(t, "dl"); tc = os.path.join(t, "tc"); ll = os.path.join(dl, "llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin")
        for k in db.PLATS: os.makedirs(os.path.join(dl, f"xcode-27-cirrus/sdks/{k}.platform/Developer/SDKs")); plistlib.dump({"Name": k}, open(os.path.join(dl, f"xcode-27-cirrus/sdks/{k}.platform/Info.plist"), "wb"))
        for d in ("swift", "swift_static"): os.makedirs(os.path.join(tc, d))
        os.makedirs(ll)
        for n in ("ld64.lld", "llvm-libtool-darwin", "dsymutil"): open(os.path.join(ll, n), "w").close()
        o = os.path.join(t, "o"); db.build(dl, o, tc); ts = os.path.join(o, "toolset.json"); lk = os.path.join(o, "toolset/bin/libtool"); swb = os.path.join(o, "toolset-swb.json")
        before = json.load(open(ts)); swb0 = open(swb, "rb").read(); want = os.path.join(os.path.abspath(ll), "llvm-libtool-darwin")
        apply(o, ll)
        assert os.readlink(lk) == want and os.path.exists(lk)
        after = json.load(open(ts)); assert after["librarian"] == {"path": "libtool"} and {k: v for k, v in after.items() if k != "librarian"} == {k: v for k, v in before.items() if k != "librarian"}
        assert os.readlink(os.path.join(o, "toolset/bin/llvm-lib")).endswith("/llvm-libtool-darwin") and open(swb, "rb").read() == swb0
        s = os.stat(ts); apply(o, ll); s2 = os.stat(ts)
        assert (s.st_ino, s.st_mtime_ns) == (s2.st_ino, s2.st_mtime_ns) and os.readlink(lk) == want
        os.unlink(lk); os.symlink("/nowhere/other", lk); apply(o, ll); assert os.readlink(lk) == want
        os.unlink(os.path.join(ll, "llvm-libtool-darwin"))
        try: apply(o, ll); raise AssertionError("expected SystemExit")
        except SystemExit as e: assert "llvm-libtool-darwin" in str(e)
    print("swift_librarian self-test ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    elif len(sys.argv) == 3: apply(sys.argv[1], sys.argv[2])
    else: raise SystemExit(__doc__)
