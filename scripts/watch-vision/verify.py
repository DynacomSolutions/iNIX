#!/usr/bin/env python3
"""Assert Mach-O (and optionally Info.plist) properties of a watchOS or visionOS output (INIX-010).

  python3 -I verify.py EXE --llvm-bin DIR --arch arm64_32 --platform watchos --minos 27.0 --sdk 27.0 --dylib libSystem [--plist Info.plist --bundle-id ID --supported-platform WatchOS]
Exit 0 only if every assertion holds; each failure is printed and the exit code is 1.
"""
import argparse, plistlib, re, subprocess, sys

# Mach-O name -> (cputype, cpusubtype, 64-bit). arm64_32 is a 32-bit file (MH_MAGIC) with the ABI64_32 cputype flag.
ARCH = {"arm64": (0x100000C, 0, True), "arm64e": (0x100000C, 2, True), "arm64_32": (0x200000C, 1, False), "x86_64": (0x1000007, 3, True)}

def inspect(exe, llvm):
    ro = subprocess.run([f"{llvm}/llvm-readobj", "--file-headers", "--macho-version-min", exe], capture_output=True, text=True).stdout
    dl = subprocess.run([f"{llvm}/llvm-objdump", "--macho", "--dylibs-used", exe], capture_output=True, text=True).stdout
    g = lambda pat: (re.search(pat, ro) or [None, None])[1]
    return {"magic": g(r"Magic: Magic\d*? \((0x\w+)\)"), "cputype": int(g(r"CpuType: .*\((0x\w+)\)\n") or "-1", 16), "cpusubtype": int(g(r"CpuSubType: .*\((0x\w+)\)\n") or "-1", 16),
            "filetype": g(r"FileType: (\w+)"), "platform": g(r"Platform: (\S+)"), "minos": g(r"Version: (\S+)"), "sdk": g(r"SDK: (\S+)"),
            "dylibs": [l.split(" (")[0].strip() for l in dl.splitlines()[1:] if l.strip()]}

def check(m, arch, platform, minos, sdk, dylibs):
    ct, st, is64 = ARCH[arch]
    c = {f"arch {arch}: cputype {hex(ct)}": m["cputype"] == ct, f"arch {arch}: cpusubtype {st}": m["cpusubtype"] == st,
         f"arch {arch}: {'64' if is64 else '32'}-bit Mach-O magic": m["magic"] == ("0xFEEDFACF" if is64 else "0xFEEDFACE"),
         "filetype Executable": m["filetype"] == "Executable", f"LC_BUILD_VERSION platform {platform}": m["platform"] == platform,
         f"LC_BUILD_VERSION minos {minos}": m["minos"] == minos, f"LC_BUILD_VERSION sdk {sdk}": m["sdk"] == sdk}
    for d in dylibs: c[f"dylib {d}"] = any(d in x for x in m["dylibs"])
    return c

if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("exe"); a.add_argument("--llvm-bin", required=True)
    for n in ("arch", "platform", "minos", "sdk"): a.add_argument("--" + n, required=True)
    a.add_argument("--dylib", action="append", default=[]); a.add_argument("--plist"); a.add_argument("--bundle-id"); a.add_argument("--supported-platform"); a = a.parse_args()
    m = inspect(a.exe, a.llvm_bin); checks = check(m, a.arch, a.platform, a.minos, a.sdk, a.dylib)
    if a.plist:
        p = plistlib.load(open(a.plist, "rb"))
        checks.update({"Info.plist CFBundleExecutable names the binary": a.exe.endswith("/" + p.get("CFBundleExecutable", "\0")),
                       f"Info.plist CFBundleIdentifier {a.bundle_id}": p.get("CFBundleIdentifier") == a.bundle_id,
                       f"Info.plist MinimumOSVersion {a.minos}": p.get("MinimumOSVersion") == a.minos,
                       f"Info.plist CFBundleSupportedPlatforms [{a.supported_platform}]": p.get("CFBundleSupportedPlatforms") == [a.supported_platform],
                       "Info.plist CFBundlePackageType APPL": p.get("CFBundlePackageType") == "APPL"})
    print(m)
    for k, v in checks.items(): print(("ok   " if v else "FAIL ") + k)
    sys.exit(0 if all(checks.values()) else 1)
