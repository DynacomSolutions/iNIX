#!/usr/bin/env python3
"""10.INIX-521: read an Xcode release straight from its public Cirrus image on Linux (no Mac, no Apple login, no disk reassembly).

  python3 -I scripts/intake/fetch.py pin     --tag 27.1 --out pin.json            resolve the tag to its manifest digest and layers
  python3 -I scripts/intake/fetch.py extract --pin pin.json --out DIR [--layer-cache DIR] [--layers 6] [--no-dyld]
  python3 -I scripts/intake/fetch.py tools   --pin pin.json --out DIR [--layer-cache DIR] [--layers 6] [--no-dyld]   only DIR/tools.json (the gate's input), no SDKs
  python3 -I scripts/intake/fetch.py --self-test

`extract` writes DIR/sdks/<Platform>.platform/{Developer/SDKs,Info.plist} for every platform (the layout of DOWNLOADS/xcode-27-cirrus/sdks), DIR/meta/version.plist and
DIR/tools.json: for each component of the drift report the version fields of its bundles and the sha256 of its binaries, read from the image without running anything.
9.INIX-586: the components also cover ictool and IconRendering (Icon Composer.app), CoreUI (Xcode's CoreThemeDefinition plus the CoreUI dylib of the
macOS dyld shared cache in the image's OS cryptex, identified by its LC_UUID), realitytool and xcstringstool; scripts/intake/gate.py gates on them.
The dyld cache is read in place through the Preboot volume (only the blocks it needs, no 7 GB os.dmg on disk); --no-dyld leaves those entries unread,
which the gate refuses.
Reuses lazy_sdks.py (layer reader), apfs_extract.py and xcode_images.py as they are; their hashes key the CI input bundles, so they are not edited.
"""
import hashlib, json, os, plistlib, re, struct, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sdk"))
sys.path += [os.environ["INIX_PYDEPS"]] if os.environ.get("INIX_PYDEPS") else []
import xcode_images  # noqa: E402

PLATFORMS = ("iPhoneOS", "iPhoneSimulator", "AppleTVOS", "AppleTVSimulator", "WatchOS", "WatchSimulator", "XROS", "XRSimulator", "MacOSX", "DriverKit")
REPO = "ghcr.io/cirruslabs/macos-tahoe-xcode"
# component -> bundles and tools of Xcode.app/Contents whose version and bytes the drift report compares. A name ending .framework/.ideplugin is a bundle: its Info.plist and main binary.
COMPONENTS = {
    "xcode": ["version.plist"],
    "actool": ["Developer/usr/bin/actool", "Frameworks/AssetCatalogFoundation.framework", "Frameworks/AssetCatalogKit.framework", "Frameworks/AssetCatalogCocoaTouchFoundation.framework",
               "Frameworks/AssetCatalogCocoaTouchKit.framework", "Frameworks/AssetCatalogAppleTVFoundation.framework", "Frameworks/AssetCatalogAppleWatchFoundation.framework",
               "Frameworks/AssetCatalogVisionFoundation.framework", "Frameworks/AssetCatalogVisionExtensions.framework"],
    "ibtool": ["Developer/usr/bin/ibtool", "Developer/usr/bin/ibtoold", "Frameworks/IBAutolayoutFoundation.framework", "Frameworks/IBCocoaTouchToolFoundation.framework",
               "PlugIns/IBBuildSupport.ideplugin", "PlugIns/IBCocoaBuildSupport.ideplugin", "PlugIns/IDEInterfaceBuilderKit.framework"],
    "momc": ["Developer/usr/bin/momc", "PlugIns/IDEModelFoundation.framework"],
    "mapc": ["Developer/usr/bin/mapc"],
    "coremlc": ["Developer/usr/bin/coremlc", "SharedFrameworks/IDEMLCompilerCore.framework"],
    "app-intents": ["Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/appintentsmetadataprocessor", "Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/appintentsnltrainingprocessor", "Developer/usr/bin/intentbuilderc",
                    "Developer/usr/bin/ssu-cli", "PlugIns/IDEIntentBuilderCore.ideplugin"],
    "signing": ["Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/codesign_allocate", "Developer/usr/bin/xcsigningtool", "Developer/usr/bin/stapler", "Developer/usr/bin/xarsigner", "Developer/usr/bin/notarytool"],
    "swift-build": ["SharedFrameworks/SwiftBuild.framework", "SharedFrameworks/XCBuild.framework", "SharedFrameworks/SwiftPM.framework", "PlugIns/IDEXCBuildSupportCore.framework",
                    "Developer/usr/bin/xcodebuild"],
    "llvm-lld": [f"Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/{t}" for t in ("clang", "ld", "swift-frontend", "swift-driver", "lipo", "dsymutil", "libtool", "dyld_info")]
               + ["Developer/Toolchains/XcodeDefault.xctoolchain/ToolchainInfo.plist"],
    # 9.INIX-586. Developer/usr/bin/ictool is only the 92 KB shim; the tool and the renderer are in Icon Composer.app (inix-509-icon-render.md).
    "ictool": ["Developer/usr/bin/ictool", "Applications/Icon Composer.app/Contents/Executables/ictool"]
              + [f"Applications/Icon Composer.app/Contents/Frameworks/{f}.framework" for f in ("IconRendering", "RenderBox", "IconComposerFoundation", "CoreSVG")]
              + [f"Applications/Icon Composer.app/Contents/Frameworks/{f}.framework/Versions/A/Resources/default.metallib" for f in ("IconRendering", "RenderBox")],  # the shaders
    # CoreUI is not in Xcode.app: it is a macOS framework, so its entries are dylibs of the dyld shared cache of the image's OS (dyld_info below).
    "coreui": ["dyld:/System/Library/PrivateFrameworks/CoreUI.framework/Versions/A/CoreUI", "dyld:/System/Library/PrivateFrameworks/CoreThemeDefinition.framework/Versions/A/CoreThemeDefinition"],
    "realitytool": ["Developer/usr/bin/realitytool", "SharedFrameworks/RealityToolKit.framework", "SharedFrameworks/RealityKitAdditions.framework"],
    "xcstringstool": ["Developer/usr/bin/xcstringstool", "SharedFrameworks/XCStringsParser.framework"],
}
STRINGS = {  # tool -> version string pattern read from the binary's bytes
    "clang": rb"Apple clang version [0-9][^\0\n]{0,80}", "swift-frontend": rb"Swift version [0-9][^\0\n]{0,100}", "ld": rb"PROJECT:ld-[0-9.]+", "swift-driver": rb"swift-driver version: [^\0\n]{0,60}",
}
MAX_HASH = 400 << 20


def _json(url, token=None, accept=None, raw=False):
    import urllib.request
    h = {k: v for k, v in (("Authorization", "Bearer " + token if token else None), ("Accept", accept)) if v}
    body = urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=60).read()
    return body if raw else json.loads(body)


def pin(tag, name=None):
    """Registry digest and layer list of REPO:tag, as a pin record shaped like scripts/sdk/xcode_images.py PINS entries."""
    tok = _json("https://ghcr.io/token?scope=repository:cirruslabs/macos-tahoe-xcode:pull")["token"]
    raw = _json(f"https://ghcr.io/v2/cirruslabs/macos-tahoe-xcode/manifests/{tag}", tok, "application/vnd.oci.image.manifest.v1+json, application/vnd.oci.image.index.v1+json", raw=True)
    m = json.loads(raw); digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    name = name or f"xcode-{tag}-cirrus"
    cur = next((k for k, p in xcode_images.PINS.items() if p["ref"] == REPO and p["tag"] == tag), None)
    disk = [l for l in m["layers"] if "disk" in l["mediaType"]]
    return {"name": name, "ref": REPO, "tag": tag, "manifest": digest, "layers": len(disk), "compressed_bytes": sum(l["size"] for l in disk),
            "committed_pin": cur, "committed_manifest": xcode_images.PINS[cur]["manifest"] if cur else None,
            "matches_committed": (xcode_images.PINS[cur]["manifest"] == digest) if cur else None,
            "pins_entry": f'    "{name}": {{"ref": "{REPO}", "tag": "{tag}", "manifest": "{digest}", "tree": "{name}/sdks"}},'}


def _plist(b):
    p = plistlib.loads(b)
    return {k: p[k] for k in ("CFBundleShortVersionString", "CFBundleVersion", "ProductBuildVersion", "SourceVersion", "CFBundleIdentifier", "DTXcodeBuild", "Version") if k in p}


def _entry(vol, base, *rels):
    for r in rels:
        e = vol.get_file_entry_by_path(base + "/" + r)
        if e is not None:
            return r, e
    return None, None


def tool_info(vol, base, path, A):
    """{file: {size, sha256, version fields or string}} for one entry of COMPONENTS."""
    out = {}
    bundle = path.endswith((".framework", ".ideplugin"))
    name = os.path.basename(path).rsplit(".", 1)[0]
    cands = ([f"{path}/Versions/A/Resources/Info.plist", f"{path}/Resources/Info.plist", f"{path}/Contents/Info.plist"] if bundle else [path] if path.endswith(".plist") else [])
    mains = ([f"{path}/Versions/A/{name}", f"{path}/{name}", f"{path}/Contents/MacOS/{name}"] if bundle else [] if path.endswith(".plist") else [path])
    if cands:
        r, e = _entry(vol, base, *cands)
        if e is not None:
            b = A.read_file(e); out[r] = {"fields": _plist(b)} if "version" in r.lower() or "Info.plist" in r else {}
            out[r]["sha256"] = hashlib.sha256(b).hexdigest()
    if mains:
        r, e = _entry(vol, base, *mains)
        if e is not None:
            row = {"size": e.size}
            if 0 < e.size <= MAX_HASH:
                b = A.read_file(e); row["sha256"] = hashlib.sha256(b).hexdigest()
                rx = STRINGS.get(os.path.basename(r))
                if rx and (m := re.search(rx, b)):
                    row["string"] = m.group(0).decode("latin-1")
            out[r] = row
    if not out:
        out[path] = {"missing": True}
    return out


class _View:
    """bytes-like slices over a pyfsapfs file entry, so dyldcache.APFS reads the cryptex os.dmg in place instead of from a 7 GB copy."""
    def __init__(self, e): self.e, self.size = e, e.size
    def __len__(self): return self.size
    def __getitem__(self, s):
        a, b = max(0, s.start or 0), min(self.size, self.size if s.stop is None else s.stop)
        if b <= a: return b""
        self.e.seek_offset(a); return self.e.read_buffer(b - a)


def _cryptex(c):
    """dyldcache.APFS over the OS cryptex (Preboot/<install id>/cryptex1/current/os.dmg) of the image's macOS, found by listing, not by a fixed id."""
    import dyldcache as D
    pre = next(c.get_volume(i) for i in range(c.number_of_volumes) if c.get_volume(i).name == "Preboot")
    for s in pre.get_file_entry_by_path("/").sub_file_entries:
        e = pre.get_file_entry_by_path(f"/{s.name}/cryptex1/current/os.dmg")
        if e is not None:
            a = D.APFS.__new__(D.APFS); a.m = _View(e); b0 = a.m[:4096]; assert b0[32:36] == b"NXSB"; a.bs = D.U("<I", b0, 36)[0]  # dyldcache.APFS.__init__ without its mmap
            best = max((D.U("<Q", b, 16)[0], b) for b in (a.blk(D.U("<Q", b0, 112)[0] + i) for i in range(D.U("<I", b0, 104)[0])) if b[32:36] == b"NXSB")
            a.nx = best[1]; cmap = a.omap(D.U("<Q", a.nx, 160)[0]); a.vsb = a.blk(cmap[D.U("<Q", a.nx, 184)[0]][1]); assert a.vsb[32:36] == b"APSB"
            a.vmap = a.omap(D.U("<Q", a.vsb, 128)[0]); a.load()
            return a, s.name
    raise FileNotFoundError("no cryptex1/current/os.dmg in the Preboot volume")


def macho_ids(h):
    """LC_UUID and LC_SOURCE_VERSION of a 64-bit Mach-O header plus its load commands."""
    magic, _, _, _, ncmds, _ = struct.unpack_from("<IiiIII", h); assert magic == 0xFEEDFACF, hex(magic)
    off, out = 32, {}
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", h, off)
        if cmd == 0x1B: out["uuid"] = h[off + 8:off + 24].hex().upper()
        elif cmd == 0x2A:
            v = struct.unpack_from("<Q", h, off + 8)[0]; out["source_version"] = ".".join(str(x) for x in (v >> 40, v >> 30 & 0x3FF, v >> 20 & 0x3FF, v >> 10 & 0x3FF, v & 0x3FF))
        off += size
    return out


def dyld_info(c, dylibs):
    """{"dyld:<path>": {uuid, source_version}} for each install path in dylibs, from the arm64e dyld shared cache of the image's OS cryptex.
    The identity is the dylib's LC_UUID: its __TEXT bytes in the cache also move with the layout of unrelated dylibs, the UUID only with a rebuild."""
    import dyldcache as D
    a, install = _cryptex(c)
    cache = D.Cache.__new__(D.Cache); cache.a = a; d = a.lookup(D.Cache.D); cache.maps = []  # dyldcache.Cache.__init__ over the in-place APFS
    for n in sorted(n for (q, n) in a.drec if q == d and re.fullmatch(r"dyld_shared_cache_arm64e(\.\d+(\.\w+)?)?", n)):
        f = D.CFile(a, D.Cache.D + n); hh = f.read(0, 0x2000); mo, mc = struct.unpack_from("<II", hh, 0x10)
        cache.maps += [(*struct.unpack_from("<QQQ", hh, mo + 32 * k), f, n) for k in range(mc)]
        if n == "dyld_shared_cache_arm64e": main = f
    io_, ic = struct.unpack_from("<II", main.read(0, 0x400), 0x1C0)  # imagesOffset, imagesCount (the 0x18 pair is 0 in a split cache)
    tab = main.read(io_, 32 * ic); want = {p: None for p in dylibs}
    for i in range(ic):
        addr, _, _, po = struct.unpack_from("<QQQI", tab, 32 * i)
        p = main.read(po, 256).split(b"\0", 1)[0].decode()
        if p in want: want[p] = addr
    out = {}
    for p, addr in want.items():
        out["dyld:" + p] = {"missing": True} if addr is None else {**macho_ids(cache.read(addr, 32 + struct.unpack("<I", cache.read(addr + 20, 4))[0])), "cryptex": install}
    return out


def extract(pinrec, out, cache=None, keep=6, dyld=True, sdks=True):
    import lazy_sdks as L, apfs_extract as A, pyfsapfs
    L.PIN = pinrec  # Registry.manifest() reads the module-level pin
    if cache:
        os.environ["INIX_LAYER_CACHE"] = cache; os.makedirs(cache, exist_ok=True)
    t0 = time.time(); reg = L.Registry(); disk = L.LazyDisk(reg.blob, reg.manifest(), keep)
    c = pyfsapfs.container(); c.open_file_object(A.Slice(disk, *A.gpt_container(disk)))
    vol = next(c.get_volume(i) for i in range(c.number_of_volumes) if c.get_volume(i).name == L.VOLUME)
    apps = [s.name for s in vol.get_file_entry_by_path("/Applications").sub_file_entries if re.fullmatch(r"Xcode[_\w.]*\.app", s.name)]
    assert apps, "no Xcode*.app in /Applications"
    app = sorted(apps)[0]; base = f"/Applications/{app}/Contents"; plat = base + "/Developer/Platforms"
    files = []
    for p in PLATFORMS if sdks else ():
        for x in ("Developer/SDKs", "Info.plist"):
            e = vol.get_file_entry_by_path(f"{plat}/{p}.platform/{x}")
            if e is None: print(f"warning: {p}.platform/{x} not in the image", file=sys.stderr); continue
            files += A.collect_tree(e, f"{p}.platform/{x}", os.path.join(out, "sdks"))
    files += A.collect_tree(vol.get_file_entry_by_path(base + "/version.plist"), "version.plist", os.path.join(out, "meta"))
    t_walk = time.time() - t0
    n = A.write_files(files, ordered=True); t_sdk = time.time() - t0
    tools = {c_: {} for c_ in COMPONENTS}
    for comp, paths in COMPONENTS.items():
        for pth in paths:
            if pth.startswith("dyld:"): tools[comp][pth] = {"unread": True}; continue  # filled below, or left unread (the gate refuses it) with --no-dyld
            tools[comp].update(tool_info(vol, base, pth, A))
    if dyld:
        got = dyld_info(c, [p[5:] for ps in COMPONENTS.values() for p in ps if p.startswith("dyld:")])
        for comp, paths in COMPONENTS.items():
            tools[comp].update({p: got[p] for p in paths if p in got})
    rec = {"app": app, "pin": {k: pinrec[k] for k in ("name", "tag", "manifest")}, "tools": tools}
    json.dump(rec, open(os.path.join(out, "tools.json"), "w"), indent=1, sort_keys=True)
    st = {"app": app, "sdk_files": n, "bytes_downloaded": reg.down, "layer_loads": disk.loads, "seconds_listing": round(t_walk, 1), "seconds_sdk_written": round(t_sdk, 1),
          "seconds_total": round(time.time() - t0, 1), "peak_rss_kb": __import__("resource").getrusage(0).ru_maxrss}
    json.dump(st, open(os.path.join(out, "fetch-stats.json"), "w"), indent=1)
    return st


def self_test():
    assert set(COMPONENTS) >= {"actool", "ibtool", "momc", "mapc", "app-intents", "signing", "swift-build", "llvm-lld", "ictool", "coreui", "realitytool", "xcstringstool"}
    assert any("Icon Composer.app" in p and p.endswith("/ictool") for p in COMPONENTS["ictool"]) and all(p.startswith("dyld:/System/") for p in COMPONENTS["coreui"])  # the real tool, not only the shim; CoreUI is the OS's
    h = bytearray(struct.pack("<IiiIIIII", 0xFEEDFACF, 0, 0, 6, 2, 56, 0, 0)); h += struct.pack("<II", 0x1B, 24) + bytes(range(16)) + struct.pack("<IIQ", 0x2A, 16, (1 << 40) | (2 << 30) | (3 << 20) | (4 << 10) | 5)
    assert macho_ids(bytes(h)) == {"uuid": bytes(range(16)).hex().upper(), "source_version": "1.2.3.4.5"}
    v = type("E", (), {"size": 10, "seek_offset": lambda s, o: setattr(s, "o", o), "read_buffer": lambda s, n: bytes(range(s.o, s.o + n))})()
    assert _View(v)[8:20] == bytes([8, 9]) and _View(v)[:2] == bytes([0, 1]) and _View(v)[11:12] == b""
    assert _plist(plistlib.dumps({"CFBundleVersion": "1", "Junk": 2})) == {"CFBundleVersion": "1"}
    assert re.search(STRINGS["clang"], b"\0Apple clang version 21.0.0 (clang-2100.0.1.2)\0").group(0).startswith(b"Apple clang version 21")
    p = pin.__doc__ and True
    print("fetch self-test ok")


if __name__ == "__main__":
    a = sys.argv[1:]; kw = dict(zip([x for x in a if x != "--no-dyld"][1::2], [x for x in a if x != "--no-dyld"][2::2]))
    if a == ["--self-test"]: self_test()
    elif a[:1] == ["pin"]: r = pin(kw["--tag"]); open(kw["--out"], "w").write(json.dumps(r, indent=1) + "\n"); print(json.dumps(r, indent=1))
    elif a[:1] in (["extract"], ["tools"]): print(json.dumps(extract(json.load(open(kw["--pin"])), kw["--out"], kw.get("--layer-cache"), int(kw.get("--layers", 6)), "--no-dyld" not in a, a[0] == "extract")))
    else: sys.exit(__doc__)
