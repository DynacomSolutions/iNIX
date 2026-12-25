#!/usr/bin/env python3
"""INIX-433: extract every Xcode 27 SDK the platform groups read, plus Contents/version.plist and the SDK inspection, from the public Cirrus image.

  python3 -I scripts/sdk/lazy_xcode.py extract --out DIR [--layers N] [--stats FILE] [--pin NAME] [--app Xcode_27.1.app]
  python3 -I scripts/sdk/lazy_xcode.py plists --out DIR [--layers N] [--stats FILE] [--pin NAME] [--app Xcode_27.1.app]

Writes DIR/sdks/<Platform>.platform/{Developer/SDKs,Info.plist}, DIR/toolchain/usr/lib/{swift,swift_static,clang,...} (10.INIX-474), DIR/meta/version.plist and DIR/inspect.json (scripts/sdk/sdkextract.py inspect), the layout of
DOWNLOADS/xcode-27-cirrus. `plists` (4.INIX-561) writes only DIR/<Platform>.platform/Info.plist and DIR/meta/version.plist, Apple's own platform
Info.plist files as the image has them, which ingest.py --platform-data reads (the DefaultProperties of swift-build's platform layer). Reuses the lazy layer reader of lazy_sdks.py (INIX-313), which stays as it is: the lld bundle key hashes it.
"""
import json, os, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lazy_sdks as L  # noqa: E402
import apfs_extract as A  # noqa: E402

PLATFORMS = ("iPhoneOS", "iPhoneSimulator", "AppleTVOS", "AppleTVSimulator", "WatchOS", "WatchSimulator", "XROS", "XRSimulator", "MacOSX")
XCODE = "/Applications/Xcode_27.app/Contents"  # --pin and --app (5.INIX-518) swap in another Cirrus image
# 10.INIX-474: the Apple Swift runtime and module folders of the Xcode toolchain (the Darwin Swift SDK bundle, scripts/ci/darwin_bundle.py); the host-side swift/host plugins are left out
TOOLCHAIN_LIB = ("swift", "swift_static", "clang", "swift-5.0", "swift-5.5", "swift-6.2")


def main(a):
    global XCODE
    kw = dict(zip(a[1::2], a[2::2])); out = kw["--out"]
    L.PIN = L.xcode_images.PINS[kw.get("--pin", "xcode-27-cirrus")]; app = kw.get("--app", "Xcode_27.app")
    XCODE = f"/Applications/{app}/Contents"; L.PREFIX = f"{XCODE}/Developer/Platforms"
    reg = L.Registry(); disk = L.LazyDisk(reg.blob, reg.manifest(), int(kw.get("--layers", 6)))
    import pyfsapfs
    c = pyfsapfs.container(); c.open_file_object(A.Slice(disk, *A.gpt_container(disk)))
    vol = next(c.get_volume(i) for i in range(c.number_of_volumes) if c.get_volume(i).name == L.VOLUME)
    files = []
    if a[0] == "plists":
        for p in PLATFORMS: files += A.collect_tree(vol.get_file_entry_by_path(f"{L.PREFIX}/{p}.platform/Info.plist"), f"{p}.platform/Info.plist", out)
        files += A.collect_tree(vol.get_file_entry_by_path(f"{XCODE}/version.plist"), "version.plist", os.path.join(out, "meta"))
        st = {"files": A.write_files(files, ordered=True), "bytes_downloaded": reg.down, "layer_loads": disk.loads, "manifest": L.PIN["manifest"]}
        print(json.dumps(st))
        if "--stats" in kw: open(kw["--stats"], "w").write(json.dumps(st) + "\n")
        return
    for p in PLATFORMS:
        for x in ("Developer/SDKs", "Info.plist"):
            rel = f"{p}.platform/{x}"
            files += A.collect_tree(vol.get_file_entry_by_path(f"{L.PREFIX}/{rel}"), rel, os.path.join(out, "sdks"))
    for d in TOOLCHAIN_LIB:
        e = vol.get_file_entry_by_path(f"{XCODE}/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/{d}")
        if e is None: continue
        files += [f for f in A.collect_tree(e, f"usr/lib/{d}", os.path.join(out, "toolchain")) if "/usr/lib/swift/host/" not in f[0]]
    files += A.collect_tree(vol.get_file_entry_by_path(f"{XCODE}/version.plist"), "version.plist", os.path.join(out, "meta"))
    # 9.INIX-585: the App Shortcuts training lists (INIX_SSU_RESOURCES of scripts/appintents/selftest.py), about 40 KB, so the byte-exact SSU check needs no Mac
    files += A.collect_tree(vol.get_file_entry_by_path(f"{XCODE}/Frameworks/SiriSSUKitModel.framework/Versions/A/Resources"), "ssu-resources", out)
    n = A.write_files(files, ordered=True)
    import sdkextract
    insp = sdkextract.inspect(os.path.join(out, "sdks"))
    json.dump(insp, open(os.path.join(out, "inspect.json"), "w"), indent=1)
    st = {"files": n, "sdks": len(insp), "bytes_downloaded": reg.down, "layer_loads": disk.loads, "peak_rss_kb": __import__("resource").getrusage(0).ru_maxrss, "manifest": L.PIN["manifest"]}
    print(json.dumps(st))
    if "--stats" in kw: open(kw["--stats"], "w").write(json.dumps(st) + "\n")


if __name__ == "__main__":
    if sys.argv[1:2] in (["extract"], ["plists"]): main(sys.argv[1:])
    else: sys.exit(__doc__)
