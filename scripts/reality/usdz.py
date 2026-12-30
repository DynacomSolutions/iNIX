#!/usr/bin/env python3 -I
"""Pack and check a plain USDZ (INIX-148), stdlib only.

  python3 -I scripts/reality/usdz.py pack <out.usdz> <root-layer> [extra files...]
  python3 -I scripts/reality/usdz.py check <file.usdz>
  python3 -I scripts/reality/usdz.py --self-test

USDZ = uncompressed zip, every file's data 64-byte aligned, first entry a USD layer. This is the
documented fallback for a Reality Composer Pro .rkassets: a .reality archive needs Apple's CoreRE
and cannot be written here (docs/research/inix-148-reality-assets.md). Entries are named by their
basename, so a layer that references siblings by relative path must sit beside them.
"""
import os, struct, sys, tempfile, zipfile

LAYERS = (".usd", ".usda", ".usdc")


def pack(out, root, extras=()):
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        for path in (root, *extras):
            name = os.path.basename(path)
            pad = (-(z.fp.tell() + 30 + len(name)) % 64)
            if 0 < pad < 4:
                pad += 64  # an extra block needs a 4-byte header
            zi = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_STORED
            zi.extra = struct.pack("<HH", 0x1986, pad - 4) + b"\0" * (pad - 4) if pad else b""
            with open(path, "rb") as fh:
                z.writestr(zi, fh.read())


def check(path):
    """Return a list of problems; empty means a valid USDZ container."""
    bad = []
    with open(path, "rb") as fh:
        raw = fh.read()
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile as e:
        return [f"not a zip: {e}"]
    infos = z.infolist()
    if not infos:
        return ["empty archive"]
    if not infos[0].filename.lower().endswith(LAYERS):
        bad.append(f"first entry {infos[0].filename!r} is not a USD layer")
    for i in infos:
        if i.compress_type != zipfile.ZIP_STORED:
            bad.append(f"{i.filename}: compressed")
        if i.flag_bits & 1:
            bad.append(f"{i.filename}: encrypted")
        n, m = struct.unpack_from("<HH", raw, i.header_offset + 26)
        if (i.header_offset + 30 + n + m) % 64:
            bad.append(f"{i.filename}: data not 64-byte aligned")
    return bad


def self_test():
    d = tempfile.mkdtemp(prefix="inix148-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
    a, b, out = (os.path.join(d, n) for n in ("Scene.usda", "tex.png", "o.usdz"))
    open(a, "w").write('#usda 1.0\n(\n    defaultPrim = "Root"\n)\ndef Xform "Root"\n{\n}\n')
    open(b, "wb").write(b"\x89PNG" * 5)
    pack(out, a, [b])
    ok = [check(out) == [], zipfile.ZipFile(out).namelist() == ["Scene.usda", "tex.png"]]
    # negatives: deflated, wrong first entry, misaligned
    bad1 = os.path.join(d, "b1.usdz")
    with zipfile.ZipFile(bad1, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(a, "Scene.usda")
    bad2 = os.path.join(d, "b2.usdz")
    with zipfile.ZipFile(bad2, "w", zipfile.ZIP_STORED) as z:
        z.write(b, "tex.png"); z.write(a, "Scene.usda")
    ok += [any("compressed" in p for p in check(bad1)), any("aligned" in p for p in check(bad2)),
           any("first entry" in p for p in check(bad2)), check(os.path.join(d, "Scene.usda"))[0].startswith("not a zip")]
    try:  # optional cross-check against real OpenUSD when pxr is installed
        from pxr import Usd
        st = Usd.Stage.Open(out); ok.append(st.GetDefaultPrim().GetName() == "Root")
    except ImportError:
        pass
    print("results", ok)
    sys.exit(0 if all(ok) else 1)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["--self-test"]:
        self_test()
    elif a[:1] == ["pack"] and len(a) >= 3:
        pack(a[1], a[2], a[3:])
    elif a[:1] == ["check"] and len(a) == 2:
        p = check(a[1]); print("\n".join(p) or "ok"); sys.exit(bool(p))
    else:
        sys.exit(__doc__)
