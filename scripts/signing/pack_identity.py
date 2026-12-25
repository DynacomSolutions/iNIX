#!/usr/bin/env python3
"""11.INIX-573: pack the identity-signed copies the scaffold harnesses wrote (stage.identity_sign, INIX_SIGN_IDENTITY) for the Mac oracle.

  pack_identity.py --work DIR --out DIR     DIR holds the harness work folders f-<name> (tvos-lab: f-tv, ...); writes <out>/*-id.ipa|zip and <out>/launch-cases.json
  pack_identity.py --self-test

Every signed copy found becomes an archive for `codesign --verify --deep --strict` (vm_codesign_identity.sh): an .ipa for an iOS-family bundle, a .zip for a macOS one. The launch set
(scripts/install/launch_identity.py) is one simulator or macOS bundle per scaffold and platform, listed in launch-cases.json with what is expected: a simulator build must launch, a device
build must be refused by the simulator, a probe must run to completion (`run`, 11.INIX-602), visionOS is refused (no simulator that launches an app). The archives carry public certificates only; they stay out of the repository.
"""
import json, os, re, shutil, stat, sys, tempfile, zipfile

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, "..", "bundle"))
from assemble import make_ipa  # noqa: E402

ROOTS = {"ios_lab": "f-ios", "ios_extensions": "f-ext", "tvos_lab": "f-tv", "visionos_lab": "f-vis", "watch_companion": "f-wc", "macos_lab": "f-mac", "ui_probes": "f-ui", "persist_net": "f-pn", "media_hw_probes": "f-mh"}
# scaffold -> [(platform, expect, path relative to the root, glob allowed)] : the launch set
LAUNCH = {
    "ios_lab": [("ios", "launch", "out/simulator/signed/IOSLab.app-id"), ("ios", "refuse", "out/device/signed/IOSLab.app-id")],
    "ios_extensions": [("ios", "launch", "out/simulator/signed-id/IOSExt.app"), ("ios", "refuse", "out/device/signed-id/IOSExt.app")],
    "tvos_lab": [("tvos", "launch", "out/simulator/signed/TVLab.app-id"), ("tvos", "refuse", "out/device/signed/TVLab.app-id")],
    "visionos_lab": [("vision", "refuse", "out/device/signed/VisionLab.app-id")],
    "watch_companion": [("ios", "launch", "signed/sim-independent/CompanionPhone.app-id"), ("watch", "launch", "signed/sim-independent/CompanionPhone.app-id/Watch/CompanionWatch.app")],
    "macos_lab": [("mac", "launch", "out/signed-id/MacLab.app")],
    "ui_probes": [("ios", "launch", "out/signed/swiftui-prog-iossimulator.app-id"), ("mac", "launch", "out/signed/swiftui-prog-macos.app-id")],
    # 11.INIX-602: the probes are command-line style apps: they call their API and return, so the promise is "runs to completion, exit 0, no crash report", not "alive after 3 s"
    "persist_net": [("ios", "run", "out/bundles/filemanager-iossimulator/signed/Probe.app-id"), ("mac", "run", "out/bundles/filemanager-macos/signed/Probe.app-id"),
                    ("ios", "run", "out/bundles/keychain-iossimulator/signed/Probe.app-id", "keychain"), ("mac", "run", "out/bundles/keychain-macos/signed/Probe.app-id", "keychain")],
    "media_hw_probes": [("ios", "run", "out/coregraphics-iossimulator-signed/CoreGraphicsProbe.app-id"), ("mac", "run", "out/coregraphics-macos-signed/CoreGraphicsProbe.app-id")],
}
NOTE = {"vision": "visionOS has no simulator that launches an app (the visionOS simulator answers SurfBoard crashed, 10.INIX-396); the device build is refused without a launch"}


def zipdir(src, name, dst):
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
        for dp, dn, fn in os.walk(src):
            for x in sorted(dn + fn):
                p = os.path.join(dp, x); rel = os.path.join(name, os.path.relpath(p, src)); st = os.lstat(p)
                if stat.S_ISLNK(st.st_mode): zi = zipfile.ZipInfo(rel); zi.external_attr = 0o120777 << 16; z.writestr(zi, os.readlink(p))
                elif stat.S_ISDIR(st.st_mode): zi = zipfile.ZipInfo(rel + "/"); zi.external_attr = (0o40755 << 16) | 0x10; z.writestr(zi, "")
                else: zi = zipfile.ZipInfo(rel); zi.external_attr = ((st.st_mode & 0o777) | 0o100000) << 16; zi.compress_type = zipfile.ZIP_DEFLATED; z.writestr(zi, open(p, "rb").read())


def pack(src, dst_noext):
    """Archive one bundle directory (a copy named *.app inside a temporary folder); returns the file name."""
    mac = os.path.isdir(src + "/Contents"); base = os.path.basename(src); base = base[:-3] if base.endswith("-id") else base
    t = tempfile.mkdtemp(); d = os.path.join(t, base); shutil.copytree(src, d, symlinks=True)
    try:
        if mac: zipdir(d, base, dst_noext + ".zip"); return os.path.basename(dst_noext) + ".zip"
        make_ipa(d, dst_noext + ".ipa"); return os.path.basename(dst_noext) + ".ipa"
    finally: shutil.rmtree(t, ignore_errors=True)


def candidates(root):
    for dp, dn, _ in os.walk(root):
        if re.search(r"/(mut|neg)", dp + "/"): dn[:] = []; continue
        for d in list(dn):
            p = os.path.join(dp, d)
            if d.endswith(".app-id") or (d.endswith(".app") and "signed-id" in (dp + "/")): yield p
        dn[:] = [d for d in dn if not d.endswith((".app", ".app-id"))]


def main(a):
    kw = dict(zip(a[::2], a[1::2])); work, out = kw["--work"], kw["--out"]; os.makedirs(out, exist_ok=True)
    n = 0
    for scaffold, root in ROOTS.items():
        r = os.path.join(work, root)
        for p in sorted(candidates(r)):
            if any(x in p for x in ("/Watch/", "/PlugIns/", "/Frameworks/", "/Contents/Library/")): continue
            tag = re.sub(r"[^A-Za-z0-9]+", "-", os.path.relpath(p, work)).strip("-")[:110]; pack(p, os.path.join(out, tag + "-id")); n += 1
    cases = []
    for scaffold, rows in LAUNCH.items():
        for platform, expect, rel, *variant in rows:
            variant = variant[0] if variant else None
            src = os.path.join(work, ROOTS[scaffold], rel)
            if not os.path.isdir(src): cases.append({"scaffold": scaffold, "platform": platform, "expect": expect, "missing": rel}); continue
            if platform == "watch":   # the watch app of the independent companion, installed alone on the watch simulator
                t = tempfile.mkdtemp(); d = os.path.join(t, "CompanionWatch.app"); shutil.copytree(src, d, symlinks=True); name = f"launch-{scaffold}-{platform}-{expect}"; f = pack(d, os.path.join(out, name)); shutil.rmtree(t)
            elif platform == "vision": f = None
            else: f = pack(src, os.path.join(out, f"launch-{scaffold}-{platform}-{expect}" + (f"-{variant}" if variant else "")))
            cases.append({"scaffold": scaffold, "platform": platform, "expect": expect, **({"variant": variant} if variant else {}), **({"file": f} if f else {}), **({"note": NOTE[platform]} if platform in NOTE else {})})
    json.dump({"cases": [c for c in cases if "missing" not in c], "missing": [c for c in cases if "missing" in c]}, open(os.path.join(out, "launch-cases.json"), "w"), indent=1)
    print(n, "archives,", len([c for c in cases if "missing" not in c]), "launch cases,", len([c for c in cases if "missing" in c]), "missing")


def self_test():
    with tempfile.TemporaryDirectory() as t:
        app = os.path.join(t, "w/f-ios/out/simulator/signed/IOSLab.app-id"); os.makedirs(app); open(app + "/Info.plist", "wb").write(b"x"); open(app + "/IOSLab", "wb").write(b"m")
        mac = os.path.join(t, "w/f-mac/out/signed-id/MacLab.app/Contents/MacOS"); os.makedirs(mac); open(mac + "/MacLab", "wb").write(b"m")
        mut = os.path.join(t, "w/f-ios/out/device/mut-x/IOSLab.app-id"); os.makedirs(mut)
        main(["--work", t + "/w", "--out", t + "/o"])
        names = sorted(os.listdir(t + "/o")); assert "launch-cases.json" in names and any(n.endswith("-id.ipa") for n in names) and any(n.endswith("-id.zip") for n in names), names
        assert not any("mut-x" in n for n in names), "mutants are not packed"
        j = json.load(open(t + "/o/launch-cases.json")); assert [c["platform"] for c in j["cases"]] == ["ios", "mac"] and len(j["missing"]) >= 5
        sys.path.insert(0, os.path.join(HERE, "..", "install")); import launch_identity  # the reader takes what the packer wrote
        rc = launch_identity.read_cases(t + "/o"); assert [c["platform"] for c in rc] == ["ios", "mac"] and all(os.path.isfile(c["file"]) for c in rc), rc
        with zipfile.ZipFile(os.path.join(t, "o", [n for n in names if n.endswith("-id.ipa")][0])) as z: assert any(x.startswith("Payload/IOSLab.app/") for x in z.namelist())
    print("pack_identity self-test ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    elif len(sys.argv) > 2: main(sys.argv[1:])
    else: sys.exit(__doc__)
