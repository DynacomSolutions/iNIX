#!/usr/bin/env python3
"""INIX-607: the .tbd stubs of one macOS SDK, read from a public Cirrus Xcode image with the lazy layer reader of scripts/sdk/lazy_sdks.py
(no Apple login, no disk reassembly, nothing but the kept files written to disk).

  python3 -I scripts/launch-static/macos_sdk.py apps --pin NAME                    list /Applications of the image (to find the Xcode app)
  python3 -I scripts/launch-static/macos_sdk.py extract --pin NAME --out DIR [--layers N] [--stats FILE]

Writes DIR/sdks/MacOSX.platform/Developer/SDKs/... with only the .tbd files, SDKSettings.json / .plist and the symbolic links (the launch-static
rules read nothing else), and DIR/meta/version.plist. The pins live here, not in scripts/sdk/xcode_images.py, because that file is hashed into the
key of the xcode-inputs bundle, whose cold build takes hours. Needs pyfsapfs and pyliblzfse (INIX_PYDEPS), as lazy_sdks.py does.
"""
import json, os, stat, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "sdk"))
import lazy_sdks as L  # noqa: E402
import apfs_extract as A  # noqa: E402

# the pin lives in scripts/sdk/lazy_lanes.py (INIX-610), which the xcode-lanes-inputs recipe reads too
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "sdk"))
import lazy_lanes  # noqa: E402
PINS = {"xcode-26.5-cirrus": lazy_lanes.XCODE265}
KEEP = lazy_lanes.STUB_KEEP


def volume(kw):
    L.PIN = PINS[kw["--pin"]]
    reg = L.Registry(); disk = L.LazyDisk(reg.blob, reg.manifest(), int(kw.get("--layers", 16)))
    import pyfsapfs
    c = pyfsapfs.container(); c.open_file_object(A.Slice(disk, *A.gpt_container(disk)))
    return reg, disk, next(c.get_volume(i) for i in range(c.number_of_volumes) if c.get_volume(i).name == L.VOLUME)


def main(a):
    kw = dict(zip(a[1::2], a[2::2]))
    reg, disk, vol = volume(kw)
    if a[0] == "apps":
        e = vol.get_file_entry_by_path("/Applications")
        print(sorted(e.get_sub_file_entry(i).name for i in range(e.number_of_sub_file_entries))); return
    out, xcode = kw["--out"], f"/Applications/{L.PIN['app']}/Contents"
    rel = "MacOSX.platform/Developer/SDKs"
    files = [f for f in A.collect_tree(vol.get_file_entry_by_path(f"{xcode}/Developer/Platforms/{rel}"), rel, os.path.join(out, "sdks"))
             if f[0].endswith(KEEP)]
    files += A.collect_tree(vol.get_file_entry_by_path(f"{xcode}/version.plist"), "version.plist", os.path.join(out, "meta"))
    st = {"files": A.write_files(files, ordered=True), "bytes_downloaded": reg.down, "layer_loads": disk.loads, "manifest": L.PIN["manifest"],
          "peak_rss_kb": __import__("resource").getrusage(0).ru_maxrss}
    print(json.dumps(st))
    if "--stats" in kw: open(kw["--stats"], "w").write(json.dumps(st) + "\n")


if __name__ == "__main__":
    if sys.argv[1:2] not in (["apps"], ["extract"]): sys.exit(__doc__)
    main(sys.argv[1:])
