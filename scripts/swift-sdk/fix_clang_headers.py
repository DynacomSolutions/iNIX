#!/usr/bin/env python3 -I
"""Add clang resource headers to an xtool-built Darwin Swift SDK bundle (INIX-087).

The source bundle is never modified. The output bundle is a shell of symlinks
to the source, except along the path swiftResourcesPath/../clang, where real
directories are created:

  <lib>/clang/<N>/include   copy of the Swift toolchain's clang resource headers
  <lib>/swift/clang         symlink ../clang/<N>   (what swiftc's clang importer reads)

<N> is the major version of the clang embedded in the Swift toolchain, because
the headers must match the clang that parses them. Use --copy to dereference
the symlinks (large). --dry-run runs a self-test on synthetic fixtures under --work.

  fix_clang_headers.py --replace --bundle ~/.swiftpm/swift-sdks/darwin.artifactbundle --swift-toolchain <swift usr>
fixes the installed bundle in place (2.INIX-425): a real copy is built beside it, checked (usr/lib/clang/*/include/stdint.h, no symlink back into the
old bundle), swapped in with one `mv -T --exchange`, and the old bundle is kept as darwin.pre-clang-headers. When the old major (17) is not the new one (21),
the Apple runtime lib/ and share/ of 17 are linked into 21, because swift/clang now points there.
--xcode-toolchain <Xcode.app/.../XcodeDefault.xctoolchain/usr> (3.INIX-442) copies swift-5.0, swift-5.5 and swift-6.2 from the Xcode toolchain into usr/lib;
check() fails when a bundle lacks them.
"""
import argparse, json, os, pathlib, re, shutil, subprocess, sys, tempfile

# 3.INIX-442: Xcode's back-deployment Swift runtime folders. xtool sdk build drops them; without them CopySwiftLibs embeds no libswift_Concurrency.
BACKDEPLOY = ("swift-5.0", "swift-5.5", "swift-6.2")


def clang_major(toolchain):
    """Major version of the toolchain's clang, from `clang --version`."""
    out = subprocess.check_output([str(toolchain / "bin/clang"), "--version"], text=True)
    return re.search(r"clang version (\d+)\.", out).group(1)


def cp(p, dst):
    """--copy: copytree takes symlinks=, copy2 does not (2.INIX-425: the --copy path crashed on a plain file)."""
    shutil.copytree(p, dst, symlinks=True) if p.is_dir() else shutil.copy2(p, dst)


def fix(src, dst, toolchain, copy=False, major=None, headers=None, xcode=None):
    src, dst, toolchain = pathlib.Path(src), pathlib.Path(dst), pathlib.Path(toolchain)
    if dst.exists():
        sys.exit(f"refusing to overwrite {dst}")
    sdk = json.loads((src / "swift-sdk.json").read_text())
    rels = {t["swiftResourcesPath"] for t in sdk["targetTriples"].values()}
    if len(rels) != 1:
        sys.exit(f"several swiftResourcesPath values: {rels}")
    res = pathlib.PurePosixPath(rels.pop())          # e.g. Developer/.../usr/lib/swift
    major = major or clang_major(toolchain)   # with --headers, --major must be given
    hdr = pathlib.Path(headers) if headers else toolchain / "lib/clang" / major / "include"
    if not (hdr / "stdbool.h").is_file():
        sys.exit(f"no stdbool.h in {hdr}")
    lib = res.parent                                  # .../usr/lib

    def put(p, d):
        """3.INIX-442: with --copy a second --replace on an already fixed bundle must not link back into it."""
        cp(p, d) if copy else os.symlink(p.resolve(), d)

    def mat(rel, dstdir, below):
        """Real dir dstdir mirroring src/rel with symlinked children, except along `below`."""
        dstdir.mkdir(parents=True)
        for name in sorted(os.listdir(src / rel)):
            child = rel / name
            if below and name == below[0]:
                if len(below) == 1:
                    continue                          # replaced by the caller
                mat(child, dstdir / name, below[1:])
            elif copy:
                p = src / child
                cp(p, dstdir / name)
            else:
                os.symlink((src / child).resolve(), dstdir / name)

    # 1. whole bundle, with the lib directory left out
    mat(pathlib.PurePosixPath("."), dst, list(lib.parts))
    # 2. lib/ itself: mirror its children except swift and clang, rebuilt below
    mat_lib = dst / lib
    mat_lib.mkdir(parents=True)
    for name in sorted(os.listdir(src / lib)):
        if name in ("swift", "clang"):
            continue
        p = src / lib / name
        if copy:
            cp(p, mat_lib / name)
        else:
            os.symlink(p.resolve(), mat_lib / name)
    # clang: keep existing versions (e.g. 17) as symlinks, add <major>/include
    clang = mat_lib / "clang"
    clang.mkdir()
    if (src / lib / "clang").is_dir():
        for name in sorted(os.listdir(src / lib / "clang")):
            if name != major:
                put(src / lib / "clang" / name, clang / name)
    (clang / major).mkdir()
    old = src / lib / "clang" / major
    if not old.is_dir():                              # 2.INIX-425: swift/clang now points at <major>, so it must carry the Apple runtime lib/ and share/ of the version xtool shipped (17)
        old = next((src / lib / "clang" / n for n in sorted(os.listdir(src / lib / "clang")) if (src / lib / "clang" / n / "lib").is_dir()), old) if (src / lib / "clang").is_dir() else old
    if old.is_dir():                                  # keep lib/ and share/ of an existing <major>
        for name in sorted(os.listdir(old)):
            if name != "include":
                put(old / name, clang / major / name)
    shutil.copytree(hdr, clang / major / "include")
    # swift: mirror, with clang -> ../clang/<major>
    sw = mat_lib / "swift"
    sw.mkdir()
    for name in sorted(os.listdir(src / res)):
        if name != "clang":
            put(src / res / name, sw / name)
    os.symlink(f"../clang/{major}", sw / "clang")
    if xcode:                                         # 3.INIX-442: take the back-deployment folders from the Xcode toolchain, replacing any stale copy
        for name in BACKDEPLOY:
            if not (pathlib.Path(xcode) / "lib" / name).is_dir():
                sys.exit(f"{xcode}/lib/{name} not found")
            if os.path.lexists(mat_lib / name):  # a copy of the bundle holds real folders, an in-place fix holds links (10.INIX-408: unlink raised IsADirectoryError)
                shutil.rmtree(mat_lib / name) if (mat_lib / name).is_dir() and not (mat_lib / name).is_symlink() else os.unlink(mat_lib / name)
            shutil.copytree(pathlib.Path(xcode) / "lib" / name, mat_lib / name, symlinks=True)
    return major


def check(dst, major):
    sdk = json.loads((pathlib.Path(dst) / "swift-sdk.json").read_text())
    for t in sdk["targetTriples"].values():
        inc = pathlib.Path(dst) / t["swiftResourcesPath"] / "clang/include/stdbool.h"
        assert inc.is_file(), inc
    assert os.readlink(pathlib.Path(dst) / t["swiftResourcesPath"] / "clang") == f"../clang/{major}"
    # 2.INIX-425: a bundle without usr/lib/clang/*/include/stdint.h breaks every clang module import (the swbuild sim and mac cells)
    assert list(pathlib.Path(dst).glob("Developer/Toolchains/*/usr/lib/clang/*/include/stdint.h")), "no usr/lib/clang/*/include/stdint.h"
    # 3.INIX-442: without usr/lib/swift-5.0, swift-5.5 and swift-6.2 CopySwiftLibs embeds no back-deployment libswift_Concurrency ("Swift libraries in the app: []")
    libs = list(pathlib.Path(dst).glob("Developer/Toolchains/*/usr/lib"))
    assert libs, "no Developer/Toolchains/*/usr/lib"
    for lib in libs:
        for name in BACKDEPLOY:
            assert any((lib / name).glob("*/*.dylib")), f"{lib / name} has no <platform>/*.dylib"
        assert any((lib / "swift-5.5").glob("*/libswift_Concurrency.dylib")), f"{lib}/swift-5.5 has no libswift_Concurrency.dylib"


def replace(bundle, toolchain, major=None, xcode=None):
    """2.INIX-425: fix BUNDLE in place. Builds the corrected copy beside it (a real copy: symlinks into BUNDLE would loop after the swap), checks it,
    swaps the two folders with one atomic `mv -T --exchange`, then renames the old bundle to <name>.pre-clang-headers (no .artifactbundle suffix, so SwiftPM ignores it)."""
    bundle = pathlib.Path(bundle).resolve()
    new = bundle.with_name(bundle.name + ".fixed")
    prev = bundle.with_name(bundle.name.replace(".artifactbundle", "") + ".pre-clang-headers")
    if prev.exists():
        sys.exit(f"{prev} exists; remove or keep it by hand first")
    major = fix(bundle, new, toolchain, copy=True, major=major, xcode=xcode)
    check(new, major)
    loops = [os.path.join(r, n) for r, ds, fs in os.walk(new) for n in ds + fs if os.path.islink(os.path.join(r, n)) and os.path.realpath(os.path.join(r, n)).startswith(str(bundle) + os.sep)]
    if loops:
        sys.exit(f"{len(loops)} symlinks in the new bundle point into the old one, e.g. {loops[0]}")
    if subprocess.run(["mv", "-T", "--exchange", str(new), str(bundle)], capture_output=True).returncode == 0:
        os.rename(new, prev)                          # atomic: the bundle path never disappears
    else:                                             # shortcut: no RENAME_EXCHANGE (old coreutils, some filesystems, the CI runner); two renames leave the path missing for microseconds
        os.rename(bundle, prev)
        os.rename(new, bundle)
    return major, prev


def selftest(work):
    with tempfile.TemporaryDirectory(dir=work) as t:
        t = pathlib.Path(t)
        lib = t / "src/Developer/Toolchains/X.xctoolchain/usr/lib"
        (lib / "swift/macosx").mkdir(parents=True)
        (lib / "clang/17/lib").mkdir(parents=True)
        os.symlink("../clang/17", lib / "swift/clang")
        (t / "src/Developer/Platforms").mkdir()
        (t / "src/toolset").mkdir()
        rel = "Developer/Toolchains/X.xctoolchain/usr/lib/swift"
        (t / "src/swift-sdk.json").write_text(json.dumps({"targetTriples": {
            "arm64-apple-ios": {"swiftResourcesPath": rel}, "arm64-apple-macosx": {"swiftResourcesPath": rel}}}))
        tc = t / "tc"
        (tc / "lib/clang/21/include").mkdir(parents=True)
        for h in ("stdbool.h", "stdint.h"): (tc / "lib/clang/21/include" / h).write_text("/* fake */\n")
        xc = t / "xc"                                 # 3.INIX-442: Xcode toolchain with the back-deployment folders
        for n in BACKDEPLOY: (xc / "lib" / n / "iphoneos").mkdir(parents=True); (xc / "lib" / n / "iphoneos/libswift_Concurrency.dylib").write_text("x")
        before = sorted(str(p.relative_to(t / "src")) for p in (t / "src").rglob("*"))
        major = fix(t / "src", t / "out", tc, major="21", xcode=xc)
        check(t / "out", major)
        assert before == sorted(str(p.relative_to(t / "src")) for p in (t / "src").rglob("*")), "source modified"
        assert (t / "out" / rel / "macosx").exists() and (t / "out/Developer/Platforms").exists()
        assert (t / "out" / rel / "../clang/17").exists()
        assert (t / "out" / rel / "../clang/21/include/stdint.h").is_file() and (t / "out" / rel / "../clang/21/lib").is_dir()  # 2.INIX-425
        assert (t / "out" / rel / "../swift-6.2/iphoneos").is_dir()
        # 3.INIX-442: a bundle without a back-deployment folder, or built without --xcode-toolchain, must fail check()
        shutil.rmtree(t / "out" / rel / "../swift-6.2/iphoneos")
        try:
            check(t / "out", major); raise SystemExit("missing swift-6.2 not detected")
        except AssertionError as e:
            assert "swift-6.2" in str(e), e
        fix(t / "src", t / "out-nobd", tc, major="21")
        try:
            check(t / "out-nobd", major); raise SystemExit("bundle without back-deployment folders not detected")
        except AssertionError as e:
            assert "swift-5.0" in str(e), e
        # a bundle without stdint.h must fail check() on that header alone (stdbool.h is still there)
        (t / "out" / rel / "../clang/21/include/stdint.h").unlink()
        try:
            check(t / "out", major)
            raise SystemExit("missing stdint.h not detected")
        except AssertionError as e:
            assert "stdint.h" in str(e), e
        try:
            fix(t / "src", t / "out", tc, major="21")
            raise AssertionError("overwrite not refused")
        except SystemExit:
            pass
        # --replace: in-place swap, no symlink into the bundle itself, old bundle kept, the bundle passes check()
        ip = t / "inplace"; shutil.copytree(t / "src", ip, symlinks=True)
        os.symlink(ip / "swift-sdk.json", ip / "toolset/loop")  # a nested absolute symlink into the bundle is copied as is: the new bundle would link into the old one
        try:
            replace(ip, tc, major="21", xcode=xc); raise AssertionError("loop not refused")
        except SystemExit as e:
            assert "point into the old one" in str(e), e
        shutil.rmtree(t / "inplace.fixed"); os.unlink(ip / "toolset/loop")
        shutil.move(ip / "Developer/Toolchains", t / "shared-toolchains"); os.symlink(t / "shared-toolchains", ip / "Developer/Toolchains")  # as after `xtool sdk install --slim`
        m2, prev = replace(ip, tc, major="21", xcode=xc)
        assert (ip / rel / "../swift-5.5/iphoneos/libswift_Concurrency.dylib").is_file()
        assert m2 == "21" and (prev / "swift-sdk.json").is_file() and not (prev / rel / "../clang/21").exists()
        assert (ip / rel / "../clang/21/include/stdint.h").is_file() and not (t / "inplace.fixed").exists()
        shutil.rmtree(prev); replace(ip, tc, major="21", xcode=xc)  # 10.INIX-408: a second swap meets real swift-5.0, 5.5 and 6.2 folders, not links
        assert (ip / rel / "../swift-5.5/iphoneos/libswift_Concurrency.dylib").is_file()
        (tc / "lib/clang/21/include/stdbool.h").unlink()
        try:
            fix(t / "src", t / "out2", tc, major="21")
            raise AssertionError("missing header not refused")
        except SystemExit:
            pass
    print("self-test ok")


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--bundle", help="source darwin.artifactbundle (read only)")
    a.add_argument("--swift-toolchain", help="Swift toolchain usr/ directory (bin/clang, lib/clang/N)")
    a.add_argument("--out", help="output bundle directory (must not exist)")
    a.add_argument("--headers", help="use this include directory instead of the toolchain's (experiments; needs --major)")
    a.add_argument("--xcode-toolchain", help="Xcode XcodeDefault.xctoolchain/usr directory: source of swift-5.0, swift-5.5, swift-6.2 (3.INIX-442)")
    a.add_argument("--major", help="clang major version directory name")
    a.add_argument("--replace", action="store_true", help="fix --bundle in place (atomic swap, old bundle kept as <name>.pre-clang-headers); needs --swift-toolchain, no --out")
    a.add_argument("--copy", action="store_true", help="copy instead of symlink the rest of the bundle")
    a.add_argument("--dry-run", action="store_true", help="self-test on synthetic fixtures, touches no real bundle")
    a.add_argument("--work", help="directory for --dry-run fixtures")
    a = a.parse_args()
    if a.dry_run:
        if not a.work:
            sys.exit("--dry-run needs --work")
        selftest(a.work)
    elif a.replace:
        if not (a.bundle and a.swift_toolchain) or a.out:
            sys.exit("--replace needs --bundle and --swift-toolchain, and no --out")
        m, prev = replace(a.bundle, a.swift_toolchain, xcode=a.xcode_toolchain)
        print(f"replaced {a.bundle} (clang {m} resource headers); old bundle kept as {prev}")
    else:
        if not (a.bundle and a.swift_toolchain and a.out):
            sys.exit("--bundle, --swift-toolchain and --out are required")
        m = fix(a.bundle, a.out, a.swift_toolchain, a.copy, a.major, a.headers, a.xcode_toolchain)
        check(a.out, m)
        print(f"wrote {a.out} with clang {m} resource headers")
