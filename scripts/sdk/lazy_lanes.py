#!/usr/bin/env python3
"""9.INIX-585: the SDKs of one Xcode lane, read from its public Cirrus image with the lazy layer reader of lazy_sdks.py (no Apple login, no disk reassembly).

  python3 -I scripts/sdk/lazy_lanes.py --out DIR --lane xcode-26-cirrus|xcode-27-cirrus|xcode-26.5-cirrus --platforms A,B [--stubs-out DIR --stub-platforms C,D] [--layers N] [--stats FILE]

Writes DIR/sdks/<Platform>.platform/{Developer/SDKs,Info.plist} of the named platforms and DIR/meta/version.plist, the layout make_swift_sdk.py and make_developer_dir.py read
(scripts/ci/xcode-lanes-inputs.sh).
INIX-610: --stubs-out DIR --stub-platforms C,D also writes DIR/sdks/<Platform>.platform/Developer/SDKs with only the .tbd stubs, SDKSettings and symbolic links of
those platforms (what scripts/launch-static/check.py sdkcheck reads), in the same pass over the image. --platforms may be empty. This file stands apart from lazy_xcode.py and xcode_images.py because those two are hashed into the key of the xcode-inputs bundle, whose cold build takes hours.
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lazy_sdks as L  # noqa: E402
import apfs_extract as A  # noqa: E402

# Xcode 26.0, 17A324, the build of the mac-vm-apple oracle runner (the digest 3.INIX-568 pins for the Xcode 26 lane of `inix build`)
XCODE26 = {"ref": "ghcr.io/cirruslabs/macos-tahoe-xcode", "tag": "26", "app": "Xcode_26.app",
           "manifest": "sha256:49c83cf0989d5c3039b8f1a5c543aa25b2cd920784fdaf30be22e18e4edeaa95", "tree": "xcode-26-cirrus/sdks"}
# INIX-607: Xcode 26.5, 17F42, macOS SDK 26.5 (the macOS host of the 11.INIX-573 launch table); digest read from the registry on 2026-10-31
XCODE265 = {"ref": "ghcr.io/cirruslabs/macos-tahoe-xcode", "tag": "26.5", "app": "Xcode_26.5.app",
            "manifest": "sha256:923c98d32e40ffadb6e6815a9722124b7a57bdf7d7763a708a2b28d1970831bd", "tree": "xcode-26.5-cirrus/sdks"}
LANE_PINS = {"xcode-26-cirrus": XCODE26, "xcode-26.5-cirrus": XCODE265}
STUB_KEEP = (".tbd", "/SDKSettings.json", "/SDKSettings.plist")


def main(a):
    kw = dict(zip(a[0::2], a[1::2])); out = kw["--out"]
    L.PIN = LANE_PINS.get(kw["--lane"]) or L.xcode_images.PINS[kw["--lane"]]
    xcode = f"/Applications/{L.PIN.get('app', 'Xcode_27.app')}/Contents"; L.PREFIX = f"{xcode}/Developer/Platforms"
    reg = L.Registry(); disk = L.LazyDisk(reg.blob, reg.manifest(), int(kw.get("--layers", 6)))
    import pyfsapfs
    c = pyfsapfs.container(); c.open_file_object(A.Slice(disk, *A.gpt_container(disk)))
    vol = next(c.get_volume(i) for i in range(c.number_of_volumes) if c.get_volume(i).name == L.VOLUME)
    files = []
    for p in filter(None, kw["--platforms"].split(",")):
        for x in ("Developer/SDKs", "Info.plist"):
            files += A.collect_tree(vol.get_file_entry_by_path(f"{L.PREFIX}/{p}.platform/{x}"), f"{p}.platform/{x}", os.path.join(out, "sdks"))
    for p in filter(None, kw.get("--stub-platforms", "").split(",")):
        rel = f"{p}.platform/Developer/SDKs"
        files += [f for f in A.collect_tree(vol.get_file_entry_by_path(f"{L.PREFIX}/{rel}"), rel, os.path.join(kw["--stubs-out"], "sdks")) if f[0].endswith(STUB_KEEP)]
    files += A.collect_tree(vol.get_file_entry_by_path(f"{xcode}/version.plist"), "version.plist", os.path.join(out, "meta"))
    st = {"files": A.write_files(files, ordered=True), "bytes_downloaded": reg.down, "layer_loads": disk.loads, "manifest": L.PIN["manifest"]}
    print(json.dumps(st))
    if "--stats" in kw: open(kw["--stats"], "w").write(json.dumps(st) + "\n")


if __name__ == "__main__":
    if len(sys.argv) < 7: sys.exit(__doc__)
    main(sys.argv[1:])
