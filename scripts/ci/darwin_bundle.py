#!/usr/bin/env python3
"""10.INIX-474: the Darwin Swift SDK bundle (~/.swiftpm/swift-sdks/darwin.artifactbundle) for a pod, assembled from the xcode-inputs tree instead of `xtool sdk build`.

  darwin_bundle.py --downloads DIR --out BUNDLE [--toolchain DIR] [--tree NAME] [--clang-include DIR]
    NAME: the extracted tree under DIR, default xcode-27-cirrus (3.INIX-568: xcode-26-cirrus for the Xcode 26 lane of `inix build`).
    --clang-include (3.INIX-568): the toolchain's usr/lib becomes a folder of links in which clang/<v>/include, and the `clang` entry of swift and
    swift_static, lead to DIR (the host clang's builtin headers, as the xtool bundle has them), not to Apple clang's: Swift Build reaches them as
    $(SWIFT_RESOURCE_DIR)/clang and the host clang cannot build Apple clang 17's arm_neon.h (bfloat16 builtins).
  darwin_bundle.py --self-test

Layout of the xtool bundle, as scripts/swiftbuild/make_swift_sdk.py reads it: Developer/Platforms/<P>.platform/Developer/SDKs (links to DOWNLOADS/xcode-27-cirrus/sdks),
Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib (link to the toolchain subset lazy_xcode.py extracts to DOWNLOADS/xcode-27-cirrus/toolchain/usr/lib), the swift-sdk.json
manifest and toolset/bin (LLVM 23.1.3 ld64.lld behind the xtool trampoline, llvm-libtool-darwin named llvm-lib as in xtool, dsymutil), and per platform the macro markers usr/lib/swift/host/plugins/lib<Module>.so and usr/bin/swift-plugin-server (a link to the
bundle's OpenAppleMacrosServer). OpenAppleMacrosServer is not touched. Nothing is copied but small files.
"""
import json, os, plistlib, shutil, sys, tempfile

PLATS = {"iPhoneOS": "iPhoneOS.sdk", "iPhoneSimulator": "iPhoneSimulator.sdk", "MacOSX": "MacOSX.sdk"}
TRIPLES = {"arm64-apple-ios": "iPhoneOS", "arm64-apple-ios-simulator": "iPhoneSimulator",
           "arm64-apple-macosx": "MacOSX"}   # 10.INIX-919, 10.INIX-942: no x86_64-apple-macosx and no x86_64-apple-ios-simulator, arm64 only
# 11.INIX-559: what an xtool bundle's platform Info.plist carries and Apple's lacks (scripts/swiftbuild/make_developer_dir.py XTOOL_DEFAULTS). Without SWIFT_RESOURCE_DIR Swift Build compiles with the
# host swiftc's own resource directory, whose dispatch/module.modulemap redefines the SDK's module Dispatch (the macos-lab swbuild-sign step failed with it).
XTOOL_DEFAULTS = {"ALTERNATE_LINKER": "lld", "CLANG_RESOURCE_DIR": "$(SWIFT_RESOURCE_DIR)/clang", "SWIFT_RESOURCE_DIR": "$(PLATFORM_DIR)/../../Toolchains/XcodeDefault.xctoolchain/usr/lib/swift"}
TC = "Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib"
PLUGINS = "usr/lib/swift/host/plugins"; MARKERS = ("SwiftUIMacros", "FoundationModelsMacros", "PreviewsMacros"); PLUGIN_LINK = {"iPhoneSimulator": "iPhoneOS"}   # as xtool 1.22.2 lays them out
HERE = os.path.dirname(os.path.abspath(__file__))


def toolchain_lib(tc, dst, clang_include):
    """DST: links to every entry of TC except clang (its version folders: links except include, which leads to CLANG_INCLUDE) and swift, swift_static
    (links to their entries except clang, which leads to DST/clang/<version> as their relative link does in the toolchain)."""
    os.makedirs(dst)
    vers = sorted(os.listdir(os.path.join(tc, "clang"))) if os.path.isdir(os.path.join(tc, "clang")) else []
    for n in sorted(os.listdir(tc)):
        src = os.path.join(tc, n)
        if n == "clang":
            for v in vers:
                d = os.path.join(dst, "clang", v); os.makedirs(d)
                for e in sorted(os.listdir(os.path.join(src, v))): os.symlink(clang_include if e == "include" else os.path.join(src, v, e), os.path.join(d, e))
                if not os.path.exists(os.path.join(d, "include")): os.symlink(clang_include, os.path.join(d, "include"))
        elif n in ("swift", "swift_static") and os.path.isdir(src):
            os.makedirs(os.path.join(dst, n))
            for e in sorted(os.listdir(src)):
                os.symlink(os.path.join(dst, "clang", vers[-1]) if e == "clang" and vers else os.path.join(src, e), os.path.join(dst, n, e))
        else: os.symlink(src, os.path.join(dst, n))


def build(dl, out, toolchain=None, tree="xcode-27-cirrus", clang_include=None):
    sdks = os.path.join(dl, tree, "sdks"); tc = toolchain or os.path.join(dl, tree, "toolchain/usr/lib")
    llvm = os.path.join(dl, "llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin")
    for p in (os.path.join(tc, "swift"), os.path.join(tc, "swift_static"), os.path.join(llvm, "ld64.lld"), os.path.join(llvm, "llvm-libtool-darwin"), *(os.path.join(sdks, f"{k}.platform/Developer/SDKs") for k in PLATS)):
        if not os.path.exists(p): raise SystemExit(f"{p} is missing")
    os.makedirs(out, exist_ok=True)
    if os.path.exists(os.path.join(out, "swift-sdk.json")): raise SystemExit(f"{out} already holds a bundle")
    for k in PLATS:
        d = os.path.join(out, f"Developer/Platforms/{k}.platform/Developer"); os.makedirs(os.path.join(d, "usr/lib"))
        os.symlink(os.path.join(sdks, f"{k}.platform/Developer/SDKs"), os.path.join(d, "SDKs"))
        # 9.INIX-585: xtool's macro plumbing, which scripts/macro-plugin-load/make_macro_bundle.py shadows: empty lib<Module>.so markers (the simulator links the device's)
        # and swift-plugin-server, the bundle's OpenAppleMacrosServer
        if k in PLUGIN_LINK: os.makedirs(os.path.join(d, "usr/lib/swift/host")); os.symlink(f"../../../../../../{PLUGIN_LINK[k]}.platform/Developer/usr/lib/swift/host/plugins", os.path.join(d, PLUGINS))
        else:
            os.makedirs(os.path.join(d, PLUGINS))
            for m in MARKERS: open(os.path.join(d, PLUGINS, f"lib{m}.so"), "w").close()
        os.makedirs(os.path.join(d, "usr/bin")); os.symlink("../../../../../../OpenAppleMacrosServer", os.path.join(d, "usr/bin/swift-plugin-server"))
        info = plistlib.load(open(os.path.join(sdks, f"{k}.platform/Info.plist"), "rb")); info.setdefault("DefaultProperties", {}).update(XTOOL_DEFAULTS)
        with open(os.path.join(out, f"Developer/Platforms/{k}.platform/Info.plist"), "wb") as f: plistlib.dump(info, f)
    if clang_include: toolchain_lib(tc, os.path.join(out, TC), os.path.abspath(clang_include))
    else: os.makedirs(os.path.dirname(os.path.join(out, TC))); os.symlink(tc, os.path.join(out, TC))
    b = os.path.join(out, "toolset/bin"); os.makedirs(os.path.join(b, "orig"))
    # 11.INIX-559: Swift Build's Libtool task runs `llvm-lib -static -arch_only ...` (the libtool command line), which only llvm-libtool-darwin parses; LLVM's llvm-lib is the Windows lib.exe flavour
    # (3.INIX-568 found the same: a SwiftPM product's Greeter.o failed with "not a COFF object")
    os.symlink(os.path.join(llvm, "llvm-libtool-darwin"), os.path.join(b, "llvm-lib")); os.symlink(os.path.join(llvm, "dsymutil"), os.path.join(b, "dsymutil"))
    os.symlink(os.path.join(llvm, "ld64.lld"), os.path.join(b, "orig/ld64.lld"))   # lld picks its flavour from argv[0], which stays ld64.lld
    shutil.copy(os.path.join(HERE, "darwin-ld64-trampoline.sh"), os.path.join(b, "ld64.lld"))
    tri = {t: {"swiftStaticResourcesPath": TC + "/swift_static", "includeSearchPaths": [f"Developer/Platforms/{p}.platform/Developer/usr/lib"],
               "librarySearchPaths": [f"Developer/Platforms/{p}.platform/Developer/usr/lib"], "swiftResourcesPath": TC + "/swift",
               "sdkRootPath": f"Developer/Platforms/{p}.platform/Developer/SDKs/{PLATS[p]}", "toolsetPaths": ["toolset.json"]} for t, p in TRIPLES.items()}
    w = lambda n, o: open(os.path.join(out, n), "w").write(json.dumps(o, indent=1) if not isinstance(o, str) else o)
    w("swift-sdk.json", {"targetTriples": tri, "schemaVersion": "4.0"})
    w("info.json", {"schemaVersion": "1.0", "artifacts": {"darwin": {"type": "swiftSDK", "version": "0.0.1", "variants": [{"path": ".", "supportedTriples": ["aarch64-unknown-linux-gnu", "x86_64-unknown-linux-gnu"]}]}}})
    w("toolset.json", {"schemaVersion": "1.0", "rootPath": "toolset/bin", "linker": {"path": "ld64.lld"}, "librarian": {"path": "llvm-lib"},
                       "swiftCompiler": {"extraCLIOptions": ["-Xfrontend", "-enable-cross-import-overlays", "-use-ld=lld"]}})
    w("toolset-swb.json", {"schemaVersion": "1.0", "rootPath": "toolset/bin", "linker": {"path": "ld64.lld"}, "librarian": {"path": "llvm-lib"}})
    w("darwin-sdk-version.txt", "epoch=4,inix-xcode-inputs\n")


def self_test():
    with tempfile.TemporaryDirectory() as t:
        dl = os.path.join(t, "dl"); tc = os.path.join(t, "tc")
        for k in PLATS: os.makedirs(os.path.join(dl, f"xcode-27-cirrus/sdks/{k}.platform/Developer/SDKs")); plistlib.dump({"Name": k}, open(os.path.join(dl, f"xcode-27-cirrus/sdks/{k}.platform/Info.plist"), "wb"))
        for d in ("swift", "swift_static"): os.makedirs(os.path.join(tc, d))
        os.makedirs(os.path.join(dl, "llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"))
        for n in ("ld64.lld", "llvm-libtool-darwin", "dsymutil"): open(os.path.join(dl, "llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin", n), "w").close()
        o = os.path.join(t, "o"); build(dl, o, tc)
        m = json.load(open(os.path.join(o, "swift-sdk.json")))["targetTriples"]
        assert sorted(m) == sorted(TRIPLES) and all(os.path.isdir(os.path.join(o, p["swiftResourcesPath"])) and os.path.isdir(os.path.dirname(os.path.join(o, p["sdkRootPath"]))) for p in m.values())
        assert os.access(os.path.join(o, "toolset/bin/ld64.lld"), os.X_OK) and os.readlink(os.path.join(o, "toolset/bin/llvm-lib")).endswith("/llvm-libtool-darwin")
        assert plistlib.load(open(os.path.join(o, "Developer/Platforms/MacOSX.platform/Info.plist"), "rb"))["DefaultProperties"]["SWIFT_RESOURCE_DIR"].endswith("usr/lib/swift")
        for k in PLATS:  # 9.INIX-585: the macro plumbing make_macro_bundle.py shadows
            d = os.path.join(o, f"Developer/Platforms/{k}.platform/Developer/usr")
            assert sorted(os.listdir(os.path.join(d, "lib/swift/host/plugins"))) == sorted(f"lib{m}.so" for m in MARKERS), k
            assert os.path.realpath(os.path.join(d, "bin/swift-plugin-server")) == os.path.join(os.path.realpath(o), "OpenAppleMacrosServer"), k
        try: build(dl, o, tc); raise AssertionError("expected refusal")
        except SystemExit: pass
        os.rename(os.path.join(dl, "xcode-27-cirrus"), os.path.join(dl, "xcode-26-cirrus")); o26 = os.path.join(t, "o26"); build(dl, o26, tc, "xcode-26-cirrus")
        assert os.readlink(os.path.join(o26, "Developer/Platforms/iPhoneOS.platform/Developer/SDKs")) == os.path.join(dl, "xcode-26-cirrus/sdks/iPhoneOS.platform/Developer/SDKs")
        for v in ("include", "lib"): os.makedirs(os.path.join(tc, "clang/17", v))
        os.symlink("../clang/17", os.path.join(tc, "swift/clang")); hi = os.path.join(t, "hostinc"); os.makedirs(hi)
        oc = os.path.join(t, "oc"); build(dl, oc, tc, "xcode-26-cirrus", hi); lib = os.path.join(oc, TC)
        assert os.path.realpath(os.path.join(lib, "swift/clang/include")) == os.path.realpath(hi) and os.path.realpath(os.path.join(lib, "clang/17/lib")) == os.path.realpath(os.path.join(tc, "clang/17/lib"))
        assert os.path.isdir(os.path.join(lib, "swift_static")) and not os.path.islink(os.path.join(lib, "swift_static"))
    print("self-test ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: self_test()
    else:
        a = dict(zip(sys.argv[1::2], sys.argv[2::2]))
        if "--downloads" not in a or "--out" not in a: sys.exit(__doc__)
        build(a["--downloads"], a["--out"], a.get("--toolchain"), a.get("--tree", "xcode-27-cirrus"), a.get("--clang-include"))
