#!/usr/bin/env python3
"""INIX-155: check that a patched ld64.lld links arm64e Objective-C, and that the stock one still does not.

  python3 -I scripts/lld-arm64e/check.py --downloads DIR --lld PATCHED_LD64_LLD [--work DIR] [--part K/2]

The patched linker comes from build.sh. Stock = LLVM 23.1.3 in DIR/llvm-23.1.3. Nothing is executed on Apple hardware.
Per device platform: an Objective-C executable, a dylib, a framework dylib plus an executable linked against it (INIX-205), a Swift executable, and a Swift library-evolution dylib plus a client (INIX-210)
(Swift 6.4.1 in DIR/swift-6.4.1, skipped with a note if absent). Each arm64e image must have cpusubtype ARM64E, chained fixups and no legacy dyld info; arm64 is the control.
Exit 0 only if all that holds and the stock linker still fails.
13.INIX-905: CI runs one cell per --part. A part checks the platforms of PARTS[K-1] and nothing else; the part with STOCK_PART also checks that the stock linker still fails.
A run without --part does every platform and the stock check, as before. scripts/ci/selftest_heavy_split.py proves that the parts together are the whole run.
"""
import argparse, os, re, struct, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
STOCK_ERROR = "has invalid width of 8 bytes at offset 0 of __DATA,__cfstring"
LC_DYLD_INFO, LC_DYLD_INFO_ONLY, LC_DYLD_CHAINED_FIXUPS = 0x22, 0x80000022, 0x80000034
# SDK dir, triple os
PLATS = {"ios": ("iPhoneOS", "ios"), "tvos": ("AppleTVOS", "tvos"), "watchos": ("WatchOS", "watchos"), "visionos": ("XROS", "xros")}


# 13.INIX-905: the platforms cost the same (the same checks each), so the parts split them evenly. STOCK_PART is the part that runs the one check that no platform owns (the stock linker still fails).
PARTS = (("ios", "tvos"), ("watchos", "visionos"))
STOCK_PART = 1

MH_EXECUTE, MH_DYLIB = 2, 6


def select_plats(part):
    """The platforms of a --part K/N run, and whether it runs the stock-linker check: every platform and the check when `part` is None."""
    if part is None:
        return list(PLATS), True
    m = re.fullmatch(r"(\d+)/(\d+)", part)
    if not m or int(m[2]) != len(PARTS) or not 1 <= int(m[1]) <= len(PARTS):
        sys.exit(f"--part {part!r}: expected K/{len(PARTS)} with 1 <= K <= {len(PARTS)}")
    return list(PARTS[int(m[1]) - 1]), int(m[1]) == STOCK_PART


def macho_filetype(b):
    return struct.unpack_from("<I", b, 12)[0]


def macho_info(b):
    """(cputype, cpusubtype & 0xff, set of load command ids) of a thin 64-bit little-endian Mach-O."""
    magic, cputype, sub, _ft, ncmds = struct.unpack_from("<IIIII", b, 0)
    if magic != 0xFEEDFACF:
        raise ValueError(f"not a thin 64-bit Mach-O (magic {magic:#x})")
    off, cmds = 32, set()
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", b, off)
        cmds.add(cmd); off += size
    return cputype, sub & 0xFF, cmds


def verdict(info, arch):
    """Problems with a linked image for arch ('arm64e' wants subtype 2 and chained fixups); [] means fine."""
    _, sub, cmds = info
    bad = []
    if sub != (2 if arch == "arm64e" else 0): bad.append(f"cpusubtype {sub}")
    if LC_DYLD_CHAINED_FIXUPS not in cmds: bad.append("no LC_DYLD_CHAINED_FIXUPS")
    if cmds & {LC_DYLD_INFO, LC_DYLD_INFO_ONLY}: bad.append("legacy LC_DYLD_INFO")
    return bad


def swift_resource_dir(sw, dest):
    """Minimal Swift resource dir (as in INIX-008): the Linux lib/swift minus the modules the Darwin SDK shadows, plus the shims modulemap. Returns lib/swift in dest."""
    res = f"{dest}/lib/swift"; os.makedirs(res, exist_ok=True)
    for e in os.listdir(f"{sw}/lib/swift"):
        if e not in ("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode") and not os.path.lexists(f"{res}/{e}"): os.symlink(f"{sw}/lib/swift/{e}", f"{res}/{e}")
    open(f"{res}/module.modulemap", "w").write(open(f"{sw}/lib/swift/shims/module.modulemap").read().replace('header "', 'header "shims/'))
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--downloads", required=True); ap.add_argument("--lld", required=True); ap.add_argument("--work")
    ap.add_argument("--part", help=f"K/{len(PARTS)}: check only the platforms of part K (13.INIX-905); default every platform and the stock-linker check")
    a = ap.parse_args(); plats, stock = select_plats(a.part)
    llvm = f"{a.downloads}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"; sdks = f"{a.downloads}/xcode-27-cirrus/sdks"
    work = a.work or tempfile.mkdtemp(prefix="lld-arm64e-"); os.makedirs(work, exist_ok=True)
    src = f"{HERE}/repro.m"; fails = []

    def link(ld, plat, arch, out):
        sdk, osn = PLATS[plat]
        argv = [f"{llvm}/clang", "-target", f"{arch}-apple-{osn}27.0", "-isysroot", f"{sdks}/{sdk}.platform/Developer/SDKs/{sdk}.sdk",
                "-mlinker-version=1000", f"--ld-path={ld}", src, "-framework", "Foundation", "-o", out]
        return subprocess.run(argv, capture_output=True, text=True)

    sw = f"{a.downloads}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"
    res = swift_resource_dir(sw, f"{work}/swift-res") if os.path.isdir(sw) else None
    if not res: print("note: no Swift toolchain under downloads, Swift cells skipped")

    def cc(ld, plat, arch, *args):
        sdk, osn = PLATS[plat]
        return [f"{llvm}/clang", "-target", f"{arch}-apple-{osn}27.0", "-isysroot", f"{sdks}/{sdk}.platform/Developer/SDKs/{sdk}.sdk", "-mlinker-version=1000", f"--ld-path={ld}", *args]

    def report(name, arch, p, out, ftype):
        if p.returncode: bad = [f"failed: {p.stderr.strip().splitlines()[-1:]}"]
        else:
            b = open(out, "rb").read(); bad = verdict(macho_info(b), arch) + ([f"filetype {macho_filetype(b)}"] if macho_filetype(b) != ftype else [])
        print(f"{'FAIL' if bad else 'ok  '} patched {name} {arch} {'; '.join(bad)}"); fails.extend(bad)

    def swiftc(arch, plat, sdkp, osn, res, *args):
        return subprocess.run([f"{sw}/bin/swiftc", "-target", f"{arch}-apple-{osn}27.0", "-sdk", sdkp, "-resource-dir", res, "-Xcc", "-isystem", "-Xcc", f"{sw}/lib/swift/clang/include",
                               "-module-cache-path", f"{work}/mc-{plat}-{arch}", "-Xcc", f"-fmodules-cache-path={work}/cmc-{plat}-{arch}", *args],
                              capture_output=True, text=True, env=dict(os.environ, LD_LIBRARY_PATH=f"{a.downloads}/swift-6.4.1/usr/lib/x86_64-linux-gnu"))

    def evo_cell(plat, arch, sw, sdkp, osn, res):
        """INIX-210: a Swift library-evolution dylib (libInixEvo.dylib) and an executable that imports it."""
        d = f"{work}/{plat}-{arch}-evo"; os.makedirs(d, exist_ok=True); o = f"{d}/evo.o"; dy = f"{d}/libInixEvo.dylib"
        c = swiftc(arch, plat, sdkp, osn, res, "-parse-as-library", "-module-name", "InixEvo", "-enable-library-evolution", "-emit-module", "-emit-module-path", f"{d}/InixEvo.swiftmodule", "-c", f"{HERE}/evo.swift", "-o", o)
        if c.returncode: report(f"{plat} swift evolution compile", arch, c, o, MH_DYLIB); return
        report(f"{plat} swift evolution dylib", arch, subprocess.run(cc(a.lld, plat, arch, o, "-dynamiclib", "-install_name", "@rpath/libInixEvo.dylib", f"-L{sdkp}/usr/lib/swift", "-framework", "Foundation", "-o", dy), capture_output=True, text=True), dy, MH_DYLIB)
        co = f"{d}/client.o"; cx = f"{d}/client"
        c = swiftc(arch, plat, sdkp, osn, res, "-I", d, "-module-name", "evoclient", "-c", f"{HERE}/evo_client.swift", "-o", co)
        if c.returncode: report(f"{plat} swift evolution client compile", arch, c, co, MH_EXECUTE); return
        report(f"{plat} exe using swift evolution dylib", arch, subprocess.run(cc(a.lld, plat, arch, co, f"-L{d}", "-lInixEvo", f"-L{sdkp}/usr/lib/swift", "-framework", "Foundation", "-Wl,-rpath,@executable_path/Frameworks", "-o", cx), capture_output=True, text=True), cx, MH_EXECUTE)

    for plat in plats:
        for arch in ("arm64e", "arm64"):
            out = f"{work}/{plat}-{arch}"; report(f"{plat} exe", arch, link(a.lld, plat, arch, out), out, MH_EXECUTE)
            lib = f"{work}/{plat}-{arch}-libinix.dylib"
            report(f"{plat} dylib", arch, subprocess.run(cc(a.lld, plat, arch, f"{HERE}/lib.m", "-dynamiclib", "-install_name", "@rpath/libinix.dylib", "-framework", "Foundation", "-o", lib), capture_output=True, text=True), lib, MH_DYLIB)
            fw = f"{work}/{plat}-{arch}-fw"; os.makedirs(f"{fw}/Inix.framework", exist_ok=True)
            report(f"{plat} framework", arch, subprocess.run(cc(a.lld, plat, arch, f"{HERE}/lib.m", "-dynamiclib", "-install_name", "@rpath/Inix.framework/Inix", "-framework", "Foundation", "-o", f"{fw}/Inix.framework/Inix"), capture_output=True, text=True), f"{fw}/Inix.framework/Inix", MH_DYLIB)
            app = f"{work}/{plat}-{arch}-app"
            report(f"{plat} exe using framework", arch, subprocess.run(cc(a.lld, plat, arch, f"{HERE}/app.m", f"-F{fw}", "-framework", "Inix", "-Wl,-rpath,@executable_path/Frameworks", "-o", app), capture_output=True, text=True), app, MH_EXECUTE)
            if res:
                sdk, osn = PLATS[plat]; sdkp = f"{sdks}/{sdk}.platform/Developer/SDKs/{sdk}.sdk"; o = f"{work}/{plat}-{arch}-swift.o"; sexe = f"{work}/{plat}-{arch}-swift"
                c = subprocess.run([f"{sw}/bin/swiftc", "-target", f"{arch}-apple-{osn}27.0", "-sdk", sdkp, "-resource-dir", res, "-Xcc", "-isystem", "-Xcc", f"{sw}/lib/swift/clang/include",
                                    "-module-cache-path", f"{work}/mc-{plat}-{arch}", "-Xcc", f"-fmodules-cache-path={work}/cmc-{plat}-{arch}", "-c", f"{HERE}/repro.swift", "-o", o],
                                   capture_output=True, text=True, env=dict(os.environ, LD_LIBRARY_PATH=f"{a.downloads}/swift-6.4.1/usr/lib/x86_64-linux-gnu"))
                if c.returncode: report(f"{plat} swift compile", arch, c, o, MH_EXECUTE); continue
                report(f"{plat} swift exe", arch, subprocess.run(cc(a.lld, plat, arch, o, f"-L{sdkp}/usr/lib/swift", "-framework", "Foundation", "-o", sexe), capture_output=True, text=True), sexe, MH_EXECUTE)
                evo_cell(plat, arch, sw, sdkp, osn, res)
    if stock:
        p = link(f"{llvm}/ld64.lld", "ios", "arm64e", f"{work}/stock-ios-arm64e")
        stock_fails = p.returncode != 0 and STOCK_ERROR in p.stderr
        print(f"{'ok  ' if stock_fails else 'FAIL'} stock ld64.lld 23.1.3 still rejects arm64e Objective-C ({STOCK_ERROR!r})")
        if not stock_fails: fails.append("stock linker no longer fails: re-evaluate whether the patch is still needed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
