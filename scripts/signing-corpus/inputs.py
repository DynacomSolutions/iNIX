#!/usr/bin/env python3
"""10.INIX-590: the inputs of the frozen Apple signing-verdict corpus, rebuilt byte for byte from committed artefacts. Standard library only, Python 3.9 compatible (it runs on the Mac VM and on Linux).

  inputs.py list                      the input ids
  inputs.py build OUT [ID...]         write the inputs under OUT/<id>/ and print "<id> <tree sha256>"
  inputs.py --self-test

A base is a signed app inside a committed zip or IPA (examples/install-artefacts, examples/runtime-artefacts). A mutation changes one thing in a copy of it (a code byte, a sealed file, an
extra file, a missing file, Info.plist, CodeResources). The tree hash covers sorted relative paths, file modes (exec bit) and contents, symlinks by target, so the Mac and the Linux side can
prove they judged the same bytes. Mutations are deterministic: no clock, no random numbers.
"""
import hashlib, os, plistlib, shutil, stat, sys, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
# id -> (archive relative to the repository, why this base is in the corpus)
BASES = {
    "ioslab-sim-adhoc": ("examples/install-artefacts/IOSLab-iphonesimulator.ipa", "iOS simulator app, ad hoc, sealed resources"),
    "tvlab-sim-adhoc": ("examples/install-artefacts/TVLab-appletvsimulator.ipa", "tvOS simulator app, ad hoc"),
    "visionlab-sim-adhoc": ("examples/install-artefacts/VisionLab-xrsimulator.ipa", "visionOS simulator app, ad hoc"),
    "watchlab-sim-adhoc": ("examples/install-artefacts/WatchLab-watchsimulator.ipa", "watchOS simulator app, ad hoc"),
    # 3.INIX-609 rebuilt MultiApp-iphonesimulator-arm64.zip with patch 0018; Apple's verdicts here were captured on the build before it, kept as -inix590.zip
    "multiapp-sim-adhoc": ("examples/runtime-artefacts/MultiApp-iphonesimulator-arm64-inix590.zip", "iOS simulator app with nested code, ad hoc"),
    "catalyst-adhoc": ("examples/runtime-artefacts/CatalystLab-maccatalyst-adhoc.zip", "Mac Catalyst app, ad hoc, two slices"),
    "catalyst-adhoc-min26": ("examples/runtime-artefacts/CatalystLab-maccatalyst-adhoc-min26.zip", "Mac Catalyst app, ad hoc, minimum OS 26"),
    "catalyst-devid-notarised": ("examples/runtime-artefacts/CatalystLab-maccatalyst-devid-notarised.zip", "Mac Catalyst app, Developer ID, notarised and stapled"),
    "catalyst-devid-notarised-min26": ("examples/runtime-artefacts/CatalystLab-maccatalyst-devid-notarised-min26.zip", "same, minimum OS 26"),
    "iphoneos-throwaway-chain": ("examples/install-artefacts/iphoneos-development.ipa", "iOS device app signed with the throwaway test chain (no Apple root)"),
    "appletvos-throwaway-chain": ("examples/install-artefacts/appletvos-development.ipa", "tvOS device app signed with the throwaway test chain"),
    "ioslab-sim-unsealed": ("examples/runtime-artefacts/IOSLab-iphonesimulator-arm64.zip", "iOS simulator app with a linker signature only, no CodeResources"),
    "tvlab-sim-unsealed": ("examples/runtime-artefacts/TVLab-appletvsimulator-arm64.zip", "tvOS simulator app, linker signature only"),
    "maclab-universal-unsealed": ("examples/runtime-artefacts/MacLab-macos-universal.zip", "macOS app, linker signature only"),
}
SEALED = [k for k in BASES if not k.endswith("-unsealed")]
MUTATIONS = ("exe-code-byte", "slice-code-byte", "sealed-file-byte", "extra-file", "sealed-file-removed", "coderesources-removed", "coderesources-byte", "info-plist-value")


def extract(archive, dest):
    """Unzip with modes and symlinks (zipfile alone drops both)."""
    with zipfile.ZipFile(archive) as z:
        for i in z.infolist():
            p = os.path.join(dest, i.filename)
            mode = (i.external_attr >> 16) & 0xFFFF
            if i.filename.endswith("/"): os.makedirs(p, exist_ok=True); continue
            os.makedirs(os.path.dirname(p), exist_ok=True)
            if stat.S_ISLNK(mode): os.symlink(z.read(i).decode(), p)
            else:
                with open(p, "wb") as f: f.write(z.read(i))
                os.chmod(p, 0o755 if mode & 0o111 else 0o644)


def find_app(root):
    for sub in ("Payload", ""):
        d = os.path.join(root, sub)
        if os.path.isdir(d):
            apps = sorted(x for x in os.listdir(d) if x.endswith(".app"))
            if apps: return os.path.join(d, apps[0])
    raise SystemExit("no .app in " + root)


def tree_hash(root):
    h = hashlib.sha256()
    for d, ds, fs in os.walk(root):
        ds.sort()
        for n in sorted(fs + [x for x in ds if os.path.islink(os.path.join(d, x))]):
            p = os.path.join(d, n); rel = os.path.relpath(p, root)
            if os.path.islink(p): h.update(("L " + rel + " " + os.readlink(p) + "\n").encode())
            elif os.path.isfile(p): h.update(("F %s %o %s\n" % (rel, 0o755 if os.stat(p).st_mode & 0o111 else 0o644, hashlib.sha256(open(p, "rb").read()).hexdigest())).encode())
    return h.hexdigest()


def layout(app):
    """(root of Info.plist and _CodeSignature, path of the main executable)"""
    for root in (app, os.path.join(app, "Contents")):
        ip = os.path.join(root, "Info.plist")
        if os.path.isfile(ip):
            name = plistlib.load(open(ip, "rb"))["CFBundleExecutable"]
            return root, os.path.join(root, "MacOS" if root != app else "", name)
    raise SystemExit("no Info.plist in " + app)


def sealed_files(app):
    root, _ = layout(app); cr = plistlib.load(open(os.path.join(root, "_CodeSignature", "CodeResources"), "rb"))
    return root, sorted(k for k, v in cr.get("files2", {}).items() if "cdhash" not in v and os.path.isfile(os.path.join(root, k)))


def flip(path, offset):
    d = bytearray(open(path, "rb").read()); d[offset] ^= 0x01; open(path, "wb").write(d)


def mutate(app, kind):
    """Apply `kind` to the app in place; returns a short description, or None when this base has nothing to mutate that way."""
    root, exe = layout(app)
    if kind == "exe-code-byte":   # a byte inside the first page of the executable's code, past the Mach-O header
        flip(exe, 0x80 if os.path.getsize(exe) > 0x100 else 0); return "bit 0 of byte 0x80 of the executable"
    if kind == "slice-code-byte":   # a fat executable only: a byte inside the first slice (the exe-code-byte offset lies in the fat header padding there)
        d = open(exe, "rb").read()
        if d[:4] not in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"): return None
        wide = d[3] == 0xbf; off = int.from_bytes(d[16:24] if wide else d[16:20], "big")
        flip(exe, off + 0x80); return "bit 0 of byte 0x80 of the first slice of the fat executable"
    if kind == "coderesources-removed":
        p = os.path.join(root, "_CodeSignature", "CodeResources")
        if not os.path.isfile(p): return None
        os.remove(p); return "CodeResources deleted"
    if kind == "coderesources-byte":
        p = os.path.join(root, "_CodeSignature", "CodeResources")
        if not os.path.isfile(p): return None
        flip(p, os.path.getsize(p) // 2); return "one bit in the middle of CodeResources"
    if kind == "extra-file":
        open(os.path.join(root, "unsealed.txt"), "w").write("not in CodeResources\n"); return "unsealed.txt added at the bundle root"
    if kind == "info-plist-value":
        p = os.path.join(root, "Info.plist")
        d = plistlib.load(open(p, "rb")); d["CFBundleVersion"] = str(d.get("CFBundleVersion", "1")) + ".1"; plistlib.dump(d, open(p, "wb"), fmt=plistlib.FMT_BINARY); return "CFBundleVersion changed"
    if kind in ("sealed-file-byte", "sealed-file-removed"):
        if not os.path.isfile(os.path.join(root, "_CodeSignature", "CodeResources")): return None
        _, files = sealed_files(app)
        files = [f for f in files if f != "Info.plist" and not f.startswith("_CodeSignature")]
        if not files: return None
        p = os.path.join(root, files[0])
        if kind == "sealed-file-removed": os.remove(p); return "removed " + files[0]
        flip(p, 0); return "bit 0 of byte 0 of " + files[0]
    raise SystemExit("unknown mutation " + kind)


def input_ids():
    ids = [(b, None) for b in BASES]
    ids += [(b, m) for b in SEALED for m in MUTATIONS]
    return ["%s" % b if m is None else "%s+%s" % (b, m) for b, m in ids]


def build(out, ids=None):
    """{id: (app path, tree sha256, mutation description or None)} for the inputs that exist (a mutation a base cannot take is left out)."""
    res = {}; cache = {}
    for i in (ids or input_ids()):
        base, _, kind = i.partition("+"); d = os.path.join(out, i)
        shutil.rmtree(d, ignore_errors=True); os.makedirs(d)
        extract(os.path.join(REPO, BASES[base][0]), d); app = find_app(d); note = None
        if kind:
            note = mutate(app, kind)
            if note is None: shutil.rmtree(d); continue
        res[i] = (app, tree_hash(d), note)
    return res


def self_test():
    import tempfile
    t = tempfile.mkdtemp()
    try:
        a = build(t, ["ioslab-sim-adhoc", "ioslab-sim-adhoc+extra-file", "ioslab-sim-unsealed+extra-file"]) if False else build(t, ["ioslab-sim-adhoc", "ioslab-sim-adhoc+extra-file"])
        b = build(t + "/2", ["ioslab-sim-adhoc", "ioslab-sim-adhoc+extra-file"])
        assert {k: v[1] for k, v in a.items()} == {k: v[1] for k, v in b.items()}, "inputs must be deterministic"
        assert a["ioslab-sim-adhoc"][1] != a["ioslab-sim-adhoc+extra-file"][1]
        assert len(set(input_ids())) == len(input_ids())
    finally: shutil.rmtree(t, ignore_errors=True)
    print("signing-corpus inputs self-test ok")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--self-test"]: self_test()
    elif a == ["list"]: print("\n".join(input_ids()))
    elif a[:1] == ["build"] and len(a) >= 2:
        for k, v in build(a[1], a[2:] or None).items(): print(k, v[1])
    else: sys.exit(__doc__)
