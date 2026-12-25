#!/usr/bin/env python3
"""INIX-382: the Xcode images the scripts read, pinned by registry digest instead of private copies.

The Xcode 26 disk is the mac-node data disk <registry>/macos-vz/xcode-disk:26-dynacom.2 (one layer, a raw disk image; set INIX_REGISTRY).
The Xcode 27 SDKs come from the public Cirrus image the mac node imports as tahoe-xcode:27-cirrus.1; that alias lives only in the
node's local cache and is not pushed, so the Cirrus digest is the pin.

  python3 -I scripts/sdk/xcode_images.py --self-test
  python3 -I scripts/sdk/xcode_images.py tree-check DOWNLOADS/xcode-27-cirrus   # the tree is exactly the stable pin (STABLE)
  python3 -I scripts/sdk/xcode_images.py check ORAS            # compare the pinned manifest digest with the registry
  python3 -I scripts/sdk/xcode_images.py fetch ORAS CACHE_DIR  # xcode-disk-26 layer into CACHE_DIR/<manifest hex>/disk.img.compressed

Extracted trees stay where they were (DOWNLOADS/xcode-disk-26/sdk-hfstar, DOWNLOADS/xcode-27-cirrus/sdks); only the raw disk is shared.
"""
import hashlib, json, os, plistlib, subprocess, sys

_REG = os.environ.get("INIX_REGISTRY", "registry.example.invalid")

PINS = {
    "xcode-disk-26": {
        "ref": f"{_REG}/macos-vz/xcode-disk", "tag": "26-dynacom.2",
        "manifest": "sha256:1055cd5082cc6aa8f9247e93b109148bba7af9ed7ccaf293ab8d0a9d9adc6dc5",
        "layer": "sha256:d4714122c98c32c7d3d5a383043ead56f876eaa341aa07ab81b26c355aa9bc77", "layer_size": 11372981005,
        "disk_sha256": "1c50cde8dcdcdbd9fef0097669c1994f3fe3a3200706b7684bf5654575cb3d38",  # uncompressed disk.img
        "created_utc": "2026-10-15T23:13:01Z", "tree": "xcode-disk-26/sdk-hfstar"},
    "xcode-27-cirrus": {
        "ref": "ghcr.io/cirruslabs/macos-tahoe-xcode", "tag": "27",
        "manifest": "sha256:71d9dc1d6c4614b7ecbb328753124912b43425fc8cf1c4085d7f352026df6601",
        "mac_node_alias": f"{_REG}/macos-vz/tahoe-xcode:27-cirrus.1",
        "tree": "xcode-27-cirrus/sdks"},
    "xcode-27.1-cirrus": {  # the stable pin (5.INIX-518, STABLE below); first read as inventory-only by 5.INIX-335
        "ref": "ghcr.io/cirruslabs/macos-tahoe-xcode", "tag": "27.1", "app": "Xcode_27.1.app",
        "manifest": "sha256:2e0dce09b0e0f18a1666c399a9bd333dbab38fad3fd40dd280aaad4be925c9d7",
        "tree": "xcode-27.1-cirrus/sdks"},
    "xcode-26-cirrus": {  # 3.INIX-568: the Xcode 26 lane of `inix build` (Xcode 26.0, 17A324, the build of the mac-vm-apple oracle runner)
        "ref": "ghcr.io/cirruslabs/macos-tahoe-xcode", "tag": "26", "app": "Xcode_26.app",
        "manifest": "sha256:49c83cf0989d5c3039b8f1a5c543aa25b2cd920784fdaf30be22e18e4edeaa95",
        "tree": "xcode-26-cirrus/sdks"},
    # 9.INIX-684: the older OS runtimes of the VM runtime checks. Public Cirrus images; the macOS version is read from the system volume
    # (SystemVersion.plist), not assumed from the tag. Only the dyld cache and a few system files are read from them (no Xcode needed).
    "macos13-cirrus": {"ref": "ghcr.io/cirruslabs/macos-ventura-xcode", "tag": "15.4", "app": "Xcode_15.4.app",
        "manifest": "sha256:54336183a4318ee35d064c65255090a15a6d20bf66e540e307820763ffe41234", "tree": "macos13-cirrus/sdks"},
    "macos15-cirrus": {"ref": "ghcr.io/cirruslabs/macos-sequoia-xcode", "tag": "16.4", "app": "Xcode_16.4.app",
        "manifest": "sha256:d25b1ba480166790c90326c33f9add68c745f38bad443db0bf803ddb50931f72", "tree": "macos15-cirrus/sdks"},
}
# 5.INIX-518: the stable lane. The CI inputs bundle and every Linux cell read the tree `xcode-27-cirrus` (the Xcode 27 line); it is built from this pin.
# Xcode 27.0 stays pinned above (xcode-27-cirrus, app Xcode_27.app) as the retained previous stable and as the build the Mac oracle runner has.
# Measured 2026-10-29: the Xcode 27.1 image ships 27.1 only for iPhoneOS and iPhoneSimulator; tvOS, watchOS, visionOS (device and simulator) and macOS are still 27.0 SDKs. tree_check() fails a tree that is not exactly this table,
# so a stale 27.0 tree can never pass as 27.1.
STABLE = {"pin": "xcode-27.1-cirrus", "build": "27A9275",
          "sdk": {"iPhoneOS": "27.1", "iPhoneSimulator": "27.1", "AppleTVOS": "27.0", "AppleTVSimulator": "27.0", "WatchOS": "27.0", "WatchSimulator": "27.0",
                  "XROS": "27.0", "XRSimulator": "27.0", "MacOSX": "27.0"}}
# The beta lane has no pin: Cirrus has published no Xcode 27.2 image (5.INIX-453). It is never mixed into STABLE.

def tree(name, downloads): return os.path.join(downloads, PINS[name]["tree"])

def provenance(name):
    """Registry reference by digest, for the evidence `origin` and `archive_sha256` fields."""
    p = PINS[name]; return {"origin_ref": f"{p['ref']}@{p['manifest']}", "tag": p["tag"], "archive_sha256": p.get("disk_sha256", p["manifest"][7:])}

def resolve(oras, name):
    p = PINS[name]
    return subprocess.run([oras, "resolve", f"{p['ref']}:{p['tag']}"], check=True, capture_output=True, text=True, timeout=60).stdout.strip()

def fetch(oras, cache, name="xcode-disk-26"):
    p = PINS[name]; assert "layer" in p, f"{name} has no registry layer to fetch"
    d = os.path.join(cache, p["manifest"][7:]); os.makedirs(d, exist_ok=True); out = os.path.join(d, "disk.img.compressed")
    if not os.path.exists(out):  # oras verifies the layer digest while it writes
        subprocess.run([oras, "blob", "fetch", f"{p['ref']}@{p['layer']}", "--output", out + ".part"], check=True, timeout=7200)
        assert os.path.getsize(out + ".part") == p["layer_size"]; os.rename(out + ".part", out)
    return out

def tree_check(root):
    """5.INIX-518: fail unless the extracted tree `root` (DOWNLOADS/xcode-27-cirrus) is exactly the stable pin: Xcode build and the SDK Version of every platform."""
    with open(os.path.join(root, "meta/version.plist"), "rb") as f: build = plistlib.load(f)["ProductBuildVersion"]
    assert build == STABLE["build"], f"{root} is Xcode build {build}, the stable pin is {STABLE['build']}"
    for plat, want in STABLE["sdk"].items():
        with open(os.path.join(root, f"sdks/{plat}.platform/Developer/SDKs/{plat}.sdk/SDKSettings.json")) as f: got = json.load(f)["Version"]
        assert got == want, f"{plat} SDK is {got}, the stable pin is {want}"
    return build

def self_test():
    for n, p in PINS.items():
        for k in ("manifest", "layer"):
            h = p.get(k, "sha256:" + "0" * 64); assert h.startswith("sha256:") and len(h) == 71 and set(h[7:]) <= set("0123456789abcdef"), (n, k)
        assert provenance(n)["origin_ref"] == f"{p['ref']}@{p['manifest']}"
    assert tree("xcode-disk-26", "/d") == "/d/xcode-disk-26/sdk-hfstar"
    assert STABLE["pin"] in PINS and PINS[STABLE["pin"]]["tag"] == "27.1" and PINS[STABLE["pin"]]["app"] == "Xcode_27.1.app"
    import tempfile
    with tempfile.TemporaryDirectory() as t:
        os.makedirs(f"{t}/meta"); plistlib.dump({"ProductBuildVersion": STABLE["build"]}, open(f"{t}/meta/version.plist", "wb"))
        for plat, v in STABLE["sdk"].items():
            os.makedirs(f"{t}/sdks/{plat}.platform/Developer/SDKs/{plat}.sdk"); json.dump({"Version": v}, open(f"{t}/sdks/{plat}.platform/Developer/SDKs/{plat}.sdk/SDKSettings.json", "w"))
        assert tree_check(t) == STABLE["build"]
        json.dump({"Version": "27.0"}, open(f"{t}/sdks/iPhoneOS.platform/Developer/SDKs/iPhoneOS.sdk/SDKSettings.json", "w"))
        try: tree_check(t)
        except AssertionError: pass
        else: raise SystemExit("a 27.0 iPhoneOS SDK must fail the stable pin")
    try: fetch("oras", "/nonexistent", "xcode-27-cirrus")
    except AssertionError: pass
    else: raise SystemExit("fetch of an unpushed image must be refused")
    print("xcode_images self-test ok")

if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--self-test"]: self_test()
    elif len(a) == 2 and a[0] == "check":
        got = resolve(a[1], "xcode-disk-26"); assert got == PINS["xcode-disk-26"]["manifest"], f"registry has {got}"; print("pin matches", got)
    elif len(a) == 2 and a[0] == "tree-check": print("stable pin ok, Xcode build", tree_check(a[1]))
    elif a == ["stable-args"]: print(f"--pin {STABLE['pin']} --app {PINS[STABLE['pin']]['app']}")  # for scripts/ci/xcode-inputs.sh
    elif len(a) == 3 and a[0] == "fetch": print(fetch(a[1], a[2]))
    else: raise SystemExit(__doc__)
