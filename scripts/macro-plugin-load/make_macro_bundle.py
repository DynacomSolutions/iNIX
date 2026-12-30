#!/usr/bin/env python3 -I
"""Write a Swift SDK bundle copy that loads the Linux Apple-macros plugin with no per-build flags (INIX-098).

  make_macro_bundle.py --bundle darwin.artifactbundle --plugin AppleMacrosPlugin --out SDKS/darwin.artifactbundle
  make_macro_bundle.py --self-test
Use the result with `swift build --swift-sdks-path SDKS` (also works on top of the make_swift_sdk.py output).

How the compiler finds the plugin: for an Apple SDK, swift-driver adds, per platform directory derived from `-sdk`
(`<sdk>/../../..`), `-external-plugin-path <platform>/Developer/usr/lib/swift/host/plugins#<platform>/Developer/usr/bin/swift-plugin-server`
(DarwinToolchain.addPluginPaths); the frontend maps every `lib<Module>.so` name in that directory to that server
(PluginLoader.getPluginMap). So the copy gets empty `lib<Module>.so` markers for the plugin's modules and a
`swift-plugin-server` that is macro_dispatch.py: it sends those modules to the plugin and everything else to the
bundle's OpenAppleMacrosServer. The original bundle is never written; the copy is a symlink farm plus those files.
Order matters for FoundationMacros, which the Linux toolchain also ships: the driver puts the platform's
`-external-plugin-path` before the toolchain's `-plugin-path` for these SDKs, and the first entry wins, so the marker
overrides the stock macro (checked in the build logs, docs/research/inix-098-macro-plugin-load.md).
"""
import argparse, json, os, shutil, stat, struct, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "swiftbuild"))
import sdk_floor
MODULES = ["SwiftDataMacros", "TipKitMacros", "AppIntentsMacros", "FoundationMacros"]
# 3.INIX-556: single macro types the plugin serves inside a module that OpenAppleMacrosServer keeps (no marker: the module's placeholder exists)
TYPES = ["PreviewsMacros.KitViewMacro", "PreviewsMacros.SwiftUIView", "PreviewsMacros.SwiftUIViewGroup_1"]  # SwiftUIView, SwiftUIViewGroup_1: 3.INIX-572
PLUGIN_DIR = "Developer/usr/lib/swift/host/plugins"
SERVER = "Developer/usr/bin/swift-plugin-server"


def shadow(src, dst, rel):
    """Make dst/rel a real directory whose parents are real too; every other entry is a symlink into src."""
    here_src, here_dst = src, dst
    os.makedirs(dst, exist_ok=True)
    for comp in rel.split("/"):
        for e in os.listdir(here_src):
            if e != comp and not os.path.lexists(os.path.join(here_dst, e)):
                os.symlink(os.path.realpath(os.path.join(here_src, e)), os.path.join(here_dst, e))
        here_src, here_dst = os.path.join(here_src, comp), os.path.join(here_dst, comp)
        if os.path.islink(here_dst):  # an earlier shadow linked it as a sibling; never write through it into the source
            os.unlink(here_dst)
        os.makedirs(here_dst, exist_ok=True)
    return here_src, here_dst


def generate(bundle, plugin, out, modules=MODULES, backend="OpenAppleMacrosServer", floor=True, previews_xcode="27"):
    if os.path.exists(out) and os.listdir(out):
        raise SystemExit(f"{out} exists and is not empty")
    if os.path.lexists(os.path.join(bundle, "macro-dispatch")):
        raise SystemExit(f"{bundle} is already a macro bundle; start from the bundle it was made from")
    if not os.access(plugin, os.X_OK):
        raise SystemExit(f"{plugin} is not an executable file")
    if not os.access(os.path.join(bundle, backend), os.X_OK):
        raise SystemExit(f"{bundle}/{backend} not found")
    plats = sorted(os.listdir(os.path.join(bundle, "Developer/Platforms")))
    # 3.INIX-572: the tvOS, visionOS and watchOS platforms of make_swift_sdk.py --xcode-sdks, when they have a plugin server
    extra = sorted(p for p in (os.listdir(os.path.join(bundle, "extra-platforms")) if os.path.isdir(os.path.join(bundle, "extra-platforms")) else [])
                   if os.path.lexists(os.path.join(bundle, "extra-platforms", p, SERVER)))
    os.makedirs(out, exist_ok=True)
    # Top level: every entry is a symlink except what the shadows below turn into directories.
    for e in os.listdir(bundle):
        if e not in ("Developer", "swift-sdk.json", "info.json") and not e.startswith("toolset"):
            os.symlink(os.path.realpath(os.path.join(bundle, e)), os.path.join(out, e))
    for e in os.listdir(bundle):  # small manifests are copied: SwiftPM resolves their relative paths from the file's own location
        p = os.path.join(bundle, e)
        if e in ("swift-sdk.json", "info.json") or (e.startswith("toolset") and os.path.isfile(p)):
            shutil.copyfile(p, os.path.join(out, e))
        elif e.startswith("toolset"):
            os.symlink(os.path.realpath(p), os.path.join(out, e))
    shutil.copy2(plugin, os.path.join(out, "AppleMacrosPlugin"))
    shutil.copy2(os.path.join(HERE, "macro_dispatch.py"), os.path.join(out, "macro-dispatch"))
    os.chmod(os.path.join(out, "macro-dispatch"), 0o755)
    cfg = {"default": backend, "routes": {m: "AppleMacrosPlugin" for m in modules + TYPES}}
    if previews_xcode != "27":  # 3.INIX-556: KitViewMacro writes the Xcode 26 #Preview text (no nonisolated / @MainActor)
        cfg["env"] = {"INIX_PREVIEWS_MACROS_XCODE": previews_xcode}
    json.dump(cfg, open(os.path.join(out, "macro-dispatch.json"), "w"), indent=1)
    for base in [f"Developer/Platforms/{p}" for p in plats] + [f"extra-platforms/{p}" for p in extra]:
        # Developer/ becomes real so the platform directory keeps the path the driver derives from `-sdk`.
        s, d = shadow(bundle, out, f"{base}/{PLUGIN_DIR}")
        for e in os.listdir(s):  # keep the empty placeholders for Apple's own modules
            if not os.path.lexists(os.path.join(d, e)):
                os.symlink(os.path.realpath(os.path.join(s, e)), os.path.join(d, e))
        for m in modules:
            open(os.path.join(d, f"lib{m}.so"), "w").close()
        s, d = shadow(bundle, out, f"{base}/{os.path.dirname(SERVER)}")
        for e in os.listdir(s):
            if e != "swift-plugin-server" and not os.path.lexists(os.path.join(d, e)):
                os.symlink(os.path.realpath(os.path.join(s, e)), os.path.join(d, e))
        os.symlink(os.path.relpath(os.path.join(out, "macro-dispatch"), d), os.path.join(d, "swift-plugin-server"))
    if floor:  # INIX-079: record the SDK version in LC_BUILD_VERSION
        sdk_floor.apply(out)
    return plats + extra


def struct_pack(n):
    return struct.pack("<Q", n)


def self_test():
    with tempfile.TemporaryDirectory() as t:
        b, o = os.path.join(t, "b"), os.path.join(t, "o")
        for p in ("MacOSX", "iPhoneOS"):
            pl = f"{b}/Developer/Platforms/{p}.platform/Developer/usr"
            os.makedirs(pl + "/lib/swift/host/plugins"); os.makedirs(pl + "/bin")
            open(pl + "/lib/swift/host/plugins/libSwiftUIMacros.so", "w").close()
            os.makedirs(f"{b}/Developer/Platforms/{p}.platform/Developer/SDKs/{p}.sdk")
        open(b + "/OpenAppleMacrosServer", "w").close(); os.chmod(b + "/OpenAppleMacrosServer", 0o755)
        json.dump({"targetTriples": {}}, open(b + "/swift-sdk.json", "w")); open(b + "/info.json", "w").write("{}")
        pg = os.path.join(t, "plug"); open(pg, "w").close(); os.chmod(pg, 0o755)
        assert generate(b, pg, o) == ["MacOSX.platform", "iPhoneOS.platform"]
        for p in ("MacOSX", "iPhoneOS"):
            d = f"{o}/Developer/Platforms/{p}.platform/Developer"
            assert sorted(os.listdir(d + "/usr/lib/swift/host/plugins")) == sorted(
                ["libSwiftUIMacros.so"] + [f"lib{m}.so" for m in MODULES]), os.listdir(d + "/usr/lib/swift/host/plugins")
            assert os.path.realpath(d + "/usr/bin/swift-plugin-server") == os.path.join(os.path.realpath(o), "macro-dispatch"), os.path.realpath(d + "/usr/bin/swift-plugin-server")
            assert os.path.isdir(d + f"/SDKs/{p}.sdk") and not os.path.islink(d)
        for p in ("MacOSX", "iPhoneOS"):
            assert not os.listdir(f"{b}/Developer/Platforms/{p}.platform/Developer/usr/bin"), "source bundle was modified"
        # 3.INIX-572: an extra platform with a plugin server (make_swift_sdk.py) is routed too; one without stays a plain link
        for p in ("XRSimulator", "AppleTVOS"):
            os.makedirs(f"{b}/extra-platforms/{p}.platform/Developer/usr/lib/swift/host/plugins"); os.makedirs(f"{b}/extra-platforms/{p}.platform/Developer/usr/bin")
            open(f"{b}/extra-platforms/{p}.platform/Developer/usr/lib/swift/host/plugins/libPreviewsMacros.so", "w").close()
        os.symlink("../../../../../OpenAppleMacrosServer", f"{b}/extra-platforms/XRSimulator.platform/Developer/{SERVER[len('Developer/'):]}")
        os.makedirs(f"{b}/extra-platforms/XRSimulator.platform/Developer/SDKs/XRSimulator.sdk")
        ox = os.path.join(t, "ox")
        assert generate(b, pg, ox) == ["MacOSX.platform", "iPhoneOS.platform", "XRSimulator.platform"]
        d = f"{ox}/extra-platforms/XRSimulator.platform/Developer"
        assert sorted(os.listdir(d + "/usr/lib/swift/host/plugins")) == sorted(["libPreviewsMacros.so"] + [f"lib{m}.so" for m in MODULES])
        assert os.path.realpath(d + "/usr/bin/swift-plugin-server") == os.path.join(os.path.realpath(ox), "macro-dispatch") and os.path.isdir(d + "/SDKs/XRSimulator.sdk")
        assert os.path.realpath(f"{ox}/extra-platforms/AppleTVOS.platform") == os.path.realpath(f"{b}/extra-platforms/AppleTVOS.platform")
        assert os.path.realpath(f"{b}/extra-platforms/XRSimulator.platform/Developer/usr/bin/swift-plugin-server") == os.path.realpath(b + "/OpenAppleMacrosServer"), "source bundle was modified"
        shutil.rmtree(f"{b}/extra-platforms")
        assert os.path.isfile(o + "/AppleMacrosPlugin") and json.load(open(o + "/macro-dispatch.json"))["routes"]["SwiftDataMacros"]
        for bad in (o, b):  # non-empty out, and a source that is already a macro bundle
            try:
                generate(b if bad == o else o, pg, bad if bad == o else os.path.join(t, "o2")); raise AssertionError("accepted")
            except SystemExit:
                pass
        # dispatcher routing
        sys.path.insert(0, HERE)
        import macro_dispatch as md
        r = {"SwiftDataMacros": "P"}
        assert md.route({"loadPluginLibrary": {"libraryPath": "x", "moduleName": "SwiftDataMacros"}}, r) == "P"
        assert md.route({"expandAttachedMacro": {"macro": {"moduleName": "SwiftDataMacros", "typeName": "t", "name": "n"}}}, r) == "P"
        assert md.route({"expandFreestandingMacro": {"macro": {"moduleName": "SwiftUIMacros"}}}, r) is None
        r2 = {"PreviewsMacros.KitViewMacro": "P"}  # 3.INIX-556: one type routed, the module's other types stay on the default
        assert md.route({"expandFreestandingMacro": {"macro": {"moduleName": "PreviewsMacros", "typeName": "KitViewMacro", "name": "Preview"}}}, r2) == "P"
        assert md.route({"expandFreestandingMacro": {"macro": {"moduleName": "PreviewsMacros", "typeName": "SwiftUIView", "name": "Preview"}}}, r2) is None
        assert md.route({"loadPluginLibrary": {"libraryPath": "x", "moduleName": "PreviewsMacros"}}, r2) is None
        assert json.load(open(o + "/macro-dispatch.json"))["routes"]["PreviewsMacros.KitViewMacro"] == "AppleMacrosPlugin"
        assert json.load(open(o + "/macro-dispatch.json"))["routes"]["PreviewsMacros.SwiftUIView"] == "AppleMacrosPlugin"
        assert json.load(open(o + "/macro-dispatch.json"))["routes"]["PreviewsMacros.SwiftUIViewGroup_1"] == "AppleMacrosPlugin"
        assert md.route({"getCapability": {}}, r) is None
        assert "env" not in json.load(open(o + "/macro-dispatch.json"))
        o3 = os.path.join(t, "o3"); generate(b, pg, o3, previews_xcode="26")
        assert json.load(open(o3 + "/macro-dispatch.json"))["env"] == {"INIX_PREVIEWS_MACROS_XCODE": "26"}
        # the dispatcher passes "env" to its backend: a shell backend echoes the variable back as one frame
        sh = os.path.join(t, "echo-env"); open(sh, "w").write('#!/bin/sh\nhead -c 8 >/dev/null; v="$INIX_PREVIEWS_MACROS_XCODE"; python3 -c "import struct,sys; b=sys.argv[1].encode(); sys.stdout.buffer.write(struct.pack(\'<Q\',len(b))+b)" "$v"\n'); os.chmod(sh, 0o755)
        c = os.path.join(t, "c.json"); json.dump({"default": "echo-env", "routes": {}, "env": {"INIX_PREVIEWS_MACROS_XCODE": "26"}}, open(c, "w"))
        import io
        req = json.dumps({"getCapability": {}}).encode(); ob = io.BytesIO()
        md.serve(c, io.BytesIO(struct_pack(len(req)) + req), ob)
        assert ob.getvalue()[8:] == b"26", ob.getvalue()
        # short frame raises EOFError
        try:
            md.read_frame(io.BytesIO(struct_pack(10) + b"abc"))
            raise AssertionError("accepted short frame")
        except EOFError:
            pass
        # end-to-end dual-backend dispatch: default (OpenAppleMacrosServer mock) + plugin (AppleMacrosPlugin mock)
        def write_mock_backend(path, tag):
            open(path, "w").write(
                "#!/usr/bin/env python3\n"
                "import json, os, struct, sys\n"
                "inp, out = sys.stdin.buffer, sys.stdout.buffer\n"
                "while True:\n"
                "    h = inp.read(8)\n"
                "    if len(h) < 8: break\n"
                "    n = struct.unpack('<Q', h)[0]\n"
                "    msg = json.loads(inp.read(n))\n"
                f"    resp = json.dumps({{'backend': {tag!r}, 'env': os.environ.get('INIX_PREVIEWS_MACROS_XCODE', ''), 'kind': next(iter(msg))}}).encode()\n"
                "    out.write(struct.pack('<Q', len(resp)) + resp); out.flush()\n"
            )
            os.chmod(path, 0o755)
        write_mock_backend(os.path.join(t, "mock-oam"), "oam")
        write_mock_backend(os.path.join(t, "mock-plugin"), "plugin")
        dual_cfg = os.path.join(t, "dual.json")
        json.dump({
            "default": "mock-oam",
            "routes": {m: "mock-plugin" for m in MODULES + TYPES},
            "env": {"INIX_PREVIEWS_MACROS_XCODE": "26"},
        }, open(dual_cfg, "w"))
        msgs = [
            {"getCapability": {}},
            {"loadPluginLibrary": {"libraryPath": "libSwiftDataMacros.so", "moduleName": "SwiftDataMacros"}},
            {"loadPluginLibrary": {"libraryPath": "libSwiftUIMacros.so", "moduleName": "SwiftUIMacros"}},
            {"expandAttachedMacro": {"macro": {"moduleName": "SwiftDataMacros", "typeName": "PersistentModelMacro", "name": "Model"}}},
            {"expandFreestandingMacro": {"macro": {"moduleName": "PreviewsMacros", "typeName": "SwiftUIView", "name": "Preview"}}},
            {"expandFreestandingMacro": {"macro": {"moduleName": "PreviewsMacros", "typeName": "OtherPreviewMacro", "name": "Preview"}}},
            {"expandFreestandingMacro": {"macro": {"moduleName": "FoundationMacros", "typeName": "PredicateMacro", "name": "Predicate"}}},
        ]
        stream = b"".join(struct_pack(len(b)) + b for b in (json.dumps(m).encode() for m in msgs))
        out_buf = io.BytesIO()
        md.serve(dual_cfg, io.BytesIO(stream), out_buf)
        resps = []
        rb = io.BytesIO(out_buf.getvalue())
        while True:
            fr = md.read_frame(rb)
            if fr is None:
                break
            resps.append(json.loads(fr))
        assert resps == [
            {"backend": "oam", "env": "26", "kind": "getCapability"},
            {"loadPluginLibraryResult": {"loaded": True, "diagnostics": []}},
            {"backend": "oam", "env": "26", "kind": "loadPluginLibrary"},
            {"backend": "plugin", "env": "26", "kind": "expandAttachedMacro"},
            {"backend": "plugin", "env": "26", "kind": "expandFreestandingMacro"},
            {"backend": "oam", "env": "26", "kind": "expandFreestandingMacro"},
            {"backend": "plugin", "env": "26", "kind": "expandFreestandingMacro"},
        ], resps
    print("self-test ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle"); ap.add_argument("--plugin"); ap.add_argument("--out"); ap.add_argument("--no-sdk-floor", action="store_true", help="skip the INIX-079 toolsets (negative tests only)"); ap.add_argument("--previews-xcode", choices=["26", "27"], default="27", help="#Preview text form of PreviewsMacros.KitViewMacro"); ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        self_test()
    elif a.bundle and a.plugin and a.out:
        print("\n".join(generate(a.bundle, a.plugin, a.out, floor=not a.no_sdk_floor, previews_xcode=a.previews_xcode)))
    else:
        ap.error("need --bundle, --plugin and --out, or --self-test")
