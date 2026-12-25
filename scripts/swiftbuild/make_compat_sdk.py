#!/usr/bin/env python3 -I
"""Install the Darwin compiler-rt and Swift back-deployment libraries into a COPY of a Swift resource directory (INIX-090).

  make_compat_sdk.py --compat-root WORK/install --bundle ~/.swiftpm/swift-sdks/darwin.artifactbundle --host-clang-resource-dir <toolchain>/usr/lib/clang/21 --out SDKS/darwin.artifactbundle
  make_compat_sdk.py --compat-root WORK/install --overlay-resource-dir RES --clang-version 21
  make_compat_sdk.py --self-test

--bundle: wraps make_swift_sdk.generate() (INIX-077) to write the Swift SDK copy, then overlays the libraries on its resources/swift.
--overlay-resource-dir: overlays an existing, caller-owned resource directory of symlinks (the INIX-011 harness builds one per run).
The overlay puts `usr/lib/swift/<platform>/*.a` of --compat-root into <resource>/<platform>/ (swift-driver:
Toolchain+LinkerSupport.swift, addArgsForBackDeployLib) and `usr/lib/clang/<ver>/lib/darwin/*` into <resource>/clang/lib/darwin/ (clangLibraryPath, sanitizer runtime lookup).
Entries that are symlinks to directories are replaced by real directories of symlinks, so nothing in the original is written.
Files of the original named libswiftCompatibility* or libclang_rt.* are dropped from the copy and replaced by the built ones.
"""
import argparse, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_swift_sdk

DROP = ("libswiftCompatibility", "libclang_rt.")


def realdir(path):
    """Make path a real directory; if it was a symlink to a directory, fill it with symlinks to the target's entries."""
    if os.path.islink(path):
        target = os.path.realpath(path); os.unlink(path); os.makedirs(path)
        for e in sorted(os.listdir(target)):
            os.symlink(os.path.join(target, e), os.path.join(path, e))
    else:
        os.makedirs(path, exist_ok=True)


def put(dst_dir, src_dir):
    realdir(dst_dir)
    for e in sorted(os.listdir(dst_dir)):
        if e.startswith(DROP):
            os.unlink(os.path.join(dst_dir, e))
    for e in sorted(os.listdir(src_dir)):
        d = os.path.join(dst_dir, e)
        if os.path.lexists(d): os.unlink(d)
        os.symlink(os.path.abspath(os.path.join(src_dir, e)), d)


def overlay(resource_dir, compat_root, clang_version):
    swift = os.path.join(compat_root, "usr/lib/swift"); rt = os.path.join(compat_root, f"usr/lib/clang/{clang_version}/lib/darwin")
    if not os.path.isdir(rt): raise SystemExit(f"{rt} not found")
    for plat in sorted(os.listdir(swift)):
        put(os.path.join(resource_dir, plat), os.path.join(swift, plat))
    clang = os.path.join(resource_dir, "clang"); realdir(clang)
    lib = os.path.join(clang, "lib"); realdir(lib)
    put(os.path.join(lib, "darwin"), rt)
    return sorted(os.listdir(swift))


def self_test():
    with tempfile.TemporaryDirectory() as t:
        j = lambda *p: os.path.join(t, *p)
        os.makedirs(j("orig/iphoneos")); open(j("orig/iphoneos/libswiftCompatibility56.a"), "w").close(); open(j("orig/iphoneos/libswiftCore.dylib"), "w").close()
        os.makedirs(j("orig/clang/lib/darwin")); open(j("orig/clang/lib/darwin/libclang_rt.osx.a"), "w").close(); open(j("orig/clang/lib/darwin/keep.txt"), "w").close(); os.makedirs(j("orig/clang/include"))
        os.makedirs(j("res")); os.symlink(j("orig/iphoneos"), j("res/iphoneos")); os.symlink(j("orig/clang"), j("res/clang"))
        os.makedirs(j("root/usr/lib/swift/iphoneos")); open(j("root/usr/lib/swift/iphoneos/libswiftCompatibility56.a"), "w").write("new")
        os.makedirs(j("root/usr/lib/swift/macosx")); os.makedirs(j("root/usr/lib/clang/21/lib/darwin")); open(j("root/usr/lib/clang/21/lib/darwin/libclang_rt.osx.a"), "w").write("new")
        assert overlay(j("res"), j("root"), "21") == ["iphoneos", "macosx"]
        assert open(j("res/iphoneos/libswiftCompatibility56.a")).read() == "new" and os.path.exists(j("res/iphoneos/libswiftCore.dylib"))
        assert open(j("res/clang/lib/darwin/libclang_rt.osx.a")).read() == "new" and os.path.exists(j("res/clang/lib/darwin/keep.txt")) and os.path.isdir(j("res/clang/include"))
        assert open(j("orig/iphoneos/libswiftCompatibility56.a")).read() == "" and open(j("orig/clang/lib/darwin/libclang_rt.osx.a")).read() == ""  # the original is untouched
    print("self-test ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--compat-root"); ap.add_argument("--bundle"); ap.add_argument("--host-clang-resource-dir"); ap.add_argument("--out")
    ap.add_argument("--overlay-resource-dir"); ap.add_argument("--clang-version", default="21"); ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        self_test()
    elif a.compat_root and a.overlay_resource_dir:
        print("\n".join(overlay(a.overlay_resource_dir, a.compat_root, a.clang_version)))
    elif a.compat_root and a.bundle and a.host_clang_resource_dir and a.out:
        triples = make_swift_sdk.generate(a.bundle, a.host_clang_resource_dir, a.out)
        res = {os.path.realpath(os.path.join(a.out, "resources", n)) for n in ("swift", "swift_static") if os.path.isdir(os.path.join(a.out, "resources", n))}
        for r in sorted(res): overlay(r, a.compat_root, a.clang_version)
        print("\n".join(triples))
    else:
        ap.error("need --compat-root with --overlay-resource-dir, or with --bundle, --host-clang-resource-dir and --out; or --self-test")
