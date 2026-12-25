#!/usr/bin/env python3 -I
"""Write a Swift SDK bundle copy whose clang resource directory has the compiler headers (INIX-077).

  make_swift_sdk.py --bundle ~/.swiftpm/swift-sdks/darwin.artifactbundle --host-clang-resource-dir <toolchain>/usr/lib/clang/21 --out SDKS/darwin.artifactbundle
  make_swift_sdk.py ... --xcode-sdks <Xcode 27 SDK extraction>/sdks     (adds the tvOS, visionOS and watchOS platforms, 4.INIX-199, with macro plugin servers, 3.INIX-572)
  make_swift_sdk.py --self-test
Use the result with `swift build --swift-sdks-path SDKS`.

Why: Swift Build derives the clang resource directory as `<swiftResourcesPath>/clang` and builds C
with clang modules. The Darwin bundle's `clang/17` holds only `lib/` and `share/`, so
`stddef.h`, `stdint.h` etc. are missing and the SDK modulemap fails with
"requires feature 'found_incompatible_headers__check_search_paths'". The copy points
`swiftResourcesPath` and `swiftStaticResourcesPath` at `resources/swift` and `resources/swift_static`:
every entry symlinked from the original, except `clang`, which links the host headers (`include`)
and the bundle's Apple runtime libraries (`lib`, `share`). The original bundle is never written.
The copy also gets per-triple toolsets that make the link record the SDK version (sdk_floor.py, INIX-079).
"""
import argparse, json, os, re, shutil, sys, tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sdk_floor


def link(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    os.symlink(os.path.abspath(src), dst)


# 4.INIX-199: platforms the xtool bundle lacks, taken from an Xcode 27 SDK extraction: platform -> (triple, template triple of the bundle whose toolset and Swift resources it shares)
EXTRA = {"AppleTVOS": ("arm64-apple-tvos", "arm64-apple-ios"), "AppleTVSimulator": ("arm64-apple-tvos-simulator", "arm64-apple-ios-simulator"),
         "XROS": ("arm64-apple-xros", "arm64-apple-ios"), "XRSimulator": ("arm64-apple-xros-simulator", "arm64-apple-ios-simulator"),
         "WatchOS": ("arm64_32-apple-watchos", "arm64-apple-ios"), "WatchSimulator": ("arm64-apple-watchos-simulator", "arm64-apple-ios-simulator")}  # watchOS: 3.INIX-537


# 3.INIX-572: where the driver looks for a platform's macro plugins (`<sdk>/../../../Developer/usr/...`, DarwinToolchain.addPluginPaths)
PLUGIN_DIR, SERVER = "usr/lib/swift/host/plugins", "usr/bin/swift-plugin-server"


def add_platforms(manifest, xcode_sdks, out, bundle=None):
    """Add the EXTRA triples to the manifest; the platform Developer folders are made under OUT/extra-platforms (the bundle itself stays untouched).
    3.INIX-572: Developer is a real folder whose entries link into the Xcode extraction, plus what the extraction lacks: the macro plugin
    markers of the bundle's iPhoneOS platform (empty lib<Module>.so for SwiftUIMacros, PreviewsMacros, FoundationModelsMacros) and a
    swift-plugin-server that is the bundle's OpenAppleMacrosServer, as on iOS and macOS. Without them the driver passes no plugin path for
    tvOS, visionOS or watchOS and every Apple macro there fails with "external macro implementation type ... could not be found"."""
    marks = []
    if bundle and os.path.isdir(os.path.join(bundle, "Developer/Platforms/iPhoneOS.platform/Developer", PLUGIN_DIR)):
        marks = sorted(os.listdir(os.path.join(bundle, "Developer/Platforms/iPhoneOS.platform/Developer", PLUGIN_DIR)))
    for plat, (triple, tmpl) in EXTRA.items():
        dev = os.path.join(xcode_sdks, plat + ".platform", "Developer")
        sdks = sorted(e for e in os.listdir(os.path.join(dev, "SDKs"))) if os.path.isdir(os.path.join(dev, "SDKs")) else []
        sdk = [e for e in sdks if re.fullmatch(plat + r"\d+(\.\d+)*\.sdk", e)]
        if not sdk:
            raise SystemExit(f"{dev}/SDKs has no versioned {plat}<version>.sdk")
        d = os.path.join(out, "extra-platforms", plat + ".platform", "Developer")
        for e in sorted(os.listdir(dev)):
            if not (marks and e == "usr"):
                link(os.path.join(dev, e), os.path.join(d, e))
        if marks:
            if os.path.isdir(os.path.join(dev, "usr")):
                raise SystemExit(f"{dev}/usr exists: merging it with the plugin markers is not supported")
            os.makedirs(os.path.join(d, PLUGIN_DIR)); os.makedirs(os.path.join(d, os.path.dirname(SERVER)))
            for m in marks:
                open(os.path.join(d, PLUGIN_DIR, m), "w").close()
            os.symlink(os.path.relpath(os.path.join(out, "OpenAppleMacrosServer"), os.path.join(d, os.path.dirname(SERVER))), os.path.join(d, SERVER))
        manifest["targetTriples"][triple] = {**json.loads(json.dumps(manifest["targetTriples"][tmpl])), "includeSearchPaths": [], "librarySearchPaths": [],
                                              "sdkRootPath": f"extra-platforms/{plat}.platform/Developer/SDKs/{sdk[-1]}"}


def generate(bundle, host_clang, out, floor=True, xcode_sdks=None):
    if os.path.exists(out) and os.listdir(out):
        raise SystemExit(f"{out} exists and is not empty")
    if not os.path.isfile(os.path.join(host_clang, "include/stddef.h")):
        raise SystemExit(f"{host_clang}/include/stddef.h not found")
    manifest = json.load(open(os.path.join(bundle, "swift-sdk.json")))
    if xcode_sdks:
        add_platforms(manifest, xcode_sdks, out, bundle)
    done = {}
    for triple, props in manifest["targetTriples"].items():
        for key, name in (("swiftResourcesPath", "swift"), ("swiftStaticResourcesPath", "swift_static")):
            orig = os.path.join(bundle, props[key])
            new = os.path.join(out, "resources", name)
            if orig not in done:
                done[orig] = new
                for e in sorted(os.listdir(orig)):
                    if e != "clang":
                        link(os.path.join(orig, e), os.path.join(new, e))
                apple = os.path.realpath(os.path.join(orig, "clang"))
                link(os.path.join(host_clang, "include"), os.path.join(new, "clang/include"))
                for e in ("lib", "share"):
                    if os.path.exists(os.path.join(apple, e)):
                        link(os.path.join(apple, e), os.path.join(new, "clang", e))
            props[key] = os.path.relpath(done[orig], out)
    # everything else stays reachable through the original bundle
    for e in os.listdir(bundle):
        if e != "swift-sdk.json":
            link(os.path.join(bundle, e), os.path.join(out, e))
    with open(os.path.join(out, "swift-sdk.json"), "w") as f:
        json.dump(manifest, f)
    if floor:  # INIX-079: record the SDK version in LC_BUILD_VERSION
        sdk_floor.apply(out)
        relocatable_linker(bundle, out)
    return sorted(manifest["targetTriples"])


def relocatable_linker(bundle, out):
    """3.INIX-537: the per-triple toolsets use OUT/toolset-inix/bin, where ld64.lld is ld64-relocatable.sh in front of the bundle's own tools;
    10.INIX-794: and libtool is libtool-front.sh, for Swift Build's `libtool -V`."""
    b = os.path.join(out, "toolset-inix", "bin"); os.makedirs(b)
    src = os.path.join(bundle, "toolset", "bin")
    for e in sorted(os.listdir(src)):
        if e not in ("ld64.lld", "libtool"): link(os.path.join(src, e), os.path.join(b, e))
    link(src, os.path.join(b, "xtool"))
    shutil.copy(os.path.join(os.path.dirname(os.path.abspath(__file__)), "ld64-relocatable.sh"), os.path.join(b, "ld64.lld"))
    # 10.INIX-794: Swift Build's `libtool -V` check (libtool-front.sh); only when the bundle has a libtool (10.INIX-798)
    if os.path.exists(os.path.join(src, "libtool")):
        shutil.copy(os.path.join(os.path.dirname(os.path.abspath(__file__)), "libtool-front.sh"), os.path.join(b, "libtool"))
    for f in sorted(os.listdir(out)):
        if f.startswith("toolset-sdkfloor-") and f.endswith(".json"):
            t = json.load(open(os.path.join(out, f))); t["rootPath"] = "toolset-inix/bin"; json.dump(t, open(os.path.join(out, f), "w"), indent=1)


def self_test():
    with tempfile.TemporaryDirectory() as t:
        b, h, o = (os.path.join(t, n) for n in ("b", "h", "o"))
        r = os.path.join(b, "R/lib/swift")
        os.makedirs(os.path.join(r, "iphoneos")); os.makedirs(os.path.join(b, "R/lib/clang/17/lib/darwin"))
        os.symlink("../clang/17", os.path.join(r, "clang"))
        os.makedirs(os.path.join(b, "R/lib/swift_static"))
        os.makedirs(os.path.join(h, "include")); open(os.path.join(h, "include/stddef.h"), "w").close()
        json.dump({"schemaVersion": "4.0", "targetTriples": {"arm64-apple-ios": {"swiftResourcesPath": "R/lib/swift", "swiftStaticResourcesPath": "R/lib/swift_static"}}}, open(os.path.join(b, "swift-sdk.json"), "w"))
        os.makedirs(os.path.join(b, "toolset"))
        assert generate(b, h, o, floor=False) == ["arm64-apple-ios"]
        p = json.load(open(os.path.join(o, "swift-sdk.json")))["targetTriples"]["arm64-apple-ios"]
        assert p["swiftResourcesPath"] == "resources/swift" and p["swiftStaticResourcesPath"] == "resources/swift_static"
        assert os.path.isfile(os.path.join(o, "resources/swift/clang/include/stddef.h"))
        assert os.path.isdir(os.path.join(o, "resources/swift/clang/lib/darwin"))
        assert os.path.isdir(os.path.join(o, "resources/swift/iphoneos")) and os.path.isdir(os.path.join(o, "toolset"))
        assert json.load(open(os.path.join(b, "swift-sdk.json")))["targetTriples"]["arm64-apple-ios"]["swiftResourcesPath"] == "R/lib/swift"
        # 4.INIX-199: the extra platforms
        x = os.path.join(t, "x")
        for plat in EXTRA:
            os.makedirs(os.path.join(x, plat + ".platform/Developer/SDKs", plat + "27.0.sdk"))
            os.symlink(plat + "27.0.sdk", os.path.join(x, plat + ".platform/Developer/SDKs", plat + ".sdk"))
        json.dump({"schemaVersion": "4.0", "targetTriples": {k: {"swiftResourcesPath": "R/lib/swift", "swiftStaticResourcesPath": "R/lib/swift_static", "sdkRootPath": "S", "toolsetPaths": ["t.json"],
                  "includeSearchPaths": ["I"], "librarySearchPaths": ["L"]} for k in ("arm64-apple-ios", "arm64-apple-ios-simulator")}}, open(os.path.join(b, "swift-sdk.json"), "w"))
        o2 = os.path.join(t, "o2")
        assert generate(b, h, o2, floor=False, xcode_sdks=x) == sorted(["arm64-apple-ios", "arm64-apple-ios-simulator"] + [v[0] for v in EXTRA.values()])
        q = json.load(open(os.path.join(o2, "swift-sdk.json")))["targetTriples"]["arm64-apple-xros-simulator"]
        assert q["sdkRootPath"] == "extra-platforms/XRSimulator.platform/Developer/SDKs/XRSimulator27.0.sdk" and q["toolsetPaths"] == ["t.json"] and q["swiftResourcesPath"] == "resources/swift"
        assert os.path.isdir(os.path.join(o2, q["sdkRootPath"])) and not os.path.lexists(os.path.join(o2, "extra-platforms/XRSimulator.platform/Developer/usr"))
        # 3.INIX-572: with plugin markers in the bundle's iPhoneOS platform, every extra platform gets the markers and the plugin server
        pd = os.path.join(b, "Developer/Platforms/iPhoneOS.platform/Developer", PLUGIN_DIR); os.makedirs(pd)
        for m in ("libPreviewsMacros.so", "libSwiftUIMacros.so"): open(os.path.join(pd, m), "w").close()
        open(os.path.join(b, "OpenAppleMacrosServer"), "w").close()
        o4 = os.path.join(t, "o4"); generate(b, h, o4, floor=False, xcode_sdks=x)
        for plat in EXTRA:
            d = os.path.join(o4, "extra-platforms", plat + ".platform/Developer")
            assert not os.path.islink(d) and os.path.islink(os.path.join(d, "SDKs")) and sorted(os.listdir(os.path.join(d, PLUGIN_DIR))) == ["libPreviewsMacros.so", "libSwiftUIMacros.so"]
            assert os.path.realpath(os.path.join(d, SERVER)) == os.path.realpath(os.path.join(b, "OpenAppleMacrosServer")) and not os.path.isabs(os.readlink(os.path.join(d, SERVER)))
            assert not os.path.exists(os.path.join(x, plat + ".platform/Developer/usr")), "source extraction was modified"
        # 3.INIX-537: ld64-relocatable.sh archives a -r link with inline objects or a -filelist, and hands any other link to xtool's trampoline
        import subprocess
        tb = os.path.join(t, "tb"); os.makedirs(os.path.join(tb, "bin", "xtool"))
        for tool in ("ld64.lld", "llvm-lib"):
            open(os.path.join(tb, "bin", "xtool", tool), "w").write('#!/bin/sh\necho "%s $*" >> "%s/calls"\n[ "%s" = llvm-lib ] && cat "$(echo "$*" | sed -n "s/.*-filelist \\([^ ]*\\).*/\\1/p")" >> "%s/calls"\nexit 0\n' % (tool, tb, tool, tb))
            os.chmod(os.path.join(tb, "bin", "xtool", tool), 0o755)
        shutil.copy(os.path.join(os.path.dirname(os.path.abspath(__file__)), "ld64-relocatable.sh"), os.path.join(tb, "bin", "ld64.lld"))
        for f in ("a.o", "b.o"): open(os.path.join(tb, f), "w").close()
        ld = lambda *x: subprocess.run([os.path.join(tb, "bin", "ld64.lld"), *x], check=True, cwd=tb)
        ld("-r", "-arch", "arm64", "-o", "out.o", "a.o", "-object_path_lto", "lto.o", "b.o", "-dependency_info", "d.dat"); ld("-dylib", "-o", "x", "a.o")
        calls = open(os.path.join(tb, "calls")).read().splitlines()
        assert calls[0].startswith("llvm-lib -static -filelist ") and calls[0].endswith(" -dependency_info d.dat -o out.o") and calls[1:3] == ["a.o", "b.o"], calls
        assert calls[3] == "ld64.lld -dylib -o x a.o", calls
        # 4.INIX-608: a prelinked archive (an `.o` that is an archive) in another link is loaded whole, inline or in a -filelist (also `list,dir`)
        open(os.path.join(tb, "p.o"), "w").write("!<arch>\n"); open(os.path.join(tb, "list"), "w").write("a.o\np.o\n")
        ld("-dylib", "-o", "y", "p.o", "a.o", "-force_load", "p.o"); ld("-dylib", "-filelist", "list,.", "-o", "z")
        calls = open(os.path.join(tb, "calls")).read().splitlines()
        assert calls[4] == "ld64.lld -dylib -o y -force_load p.o a.o -force_load p.o", calls
        assert calls[5].startswith("ld64.lld -dylib -filelist /") and calls[5].endswith(",. -o z -force_load ./p.o"), calls
        # 10.INIX-794: relocatable_linker's libtool. Swift Build reads `libtool -V` for an Apple platform and needs ^Apple Inc. version .*-N$ (the bundle's
        # libtool is llvm-libtool-darwin since 10.INIX-798, which prints the LLVM banner); every other call goes to the bundle's libtool unchanged
        bun = os.path.join(t, "bun"); os.makedirs(os.path.join(bun, "toolset", "bin")); o4 = os.path.join(t, "o794"); os.makedirs(o4)
        for tool in ("libtool", "ld64.lld"):
            open(os.path.join(bun, "toolset", "bin", tool), "w").write('#!/bin/sh\necho "%s $*"\n' % tool); os.chmod(os.path.join(bun, "toolset", "bin", tool), 0o755)
        relocatable_linker(bun, o4); lt = os.path.join(o4, "toolset-inix", "bin", "libtool")
        v = subprocess.run([lt, "-V"], capture_output=True, text=True).stdout.strip()
        assert re.fullmatch(r"Apple Inc\. version .*-[0-9.]+", v), v
        r = subprocess.run([lt, "-static", "-arch_only", "arm64", "-o", "x.a", "a.o"], capture_output=True, text=True)
        assert r.returncode == 0 and r.stdout.strip() == "libtool -static -arch_only arm64 -o x.a a.o", r
        os.makedirs(os.path.join(t, "bad/XROS.platform/Developer/SDKs"))
        try: add_platforms({"targetTriples": {}}, os.path.join(t, "bad"), os.path.join(t, "o3")); raise AssertionError("expected refusal")
        except SystemExit: pass
    print("self-test ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle"); ap.add_argument("--host-clang-resource-dir"); ap.add_argument("--out"); ap.add_argument("--xcode-sdks", help="Xcode 27 SDK extraction (its sdks folder): add the tvOS and visionOS platforms"); ap.add_argument("--no-sdk-floor", action="store_true", help="skip the INIX-079 toolsets (negative tests only)"); ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        self_test()
    elif a.bundle and a.host_clang_resource_dir and a.out:
        print("\n".join(generate(a.bundle, a.host_clang_resource_dir, a.out, not a.no_sdk_floor, a.xcode_sdks)))
    else:
        ap.error("need --bundle, --host-clang-resource-dir and --out, or --self-test")
