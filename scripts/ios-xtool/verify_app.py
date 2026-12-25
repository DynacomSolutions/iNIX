#!/usr/bin/env python3
"""Assert Mach-O and Info.plist properties of an xtool-built .app (INIX-007).

  python3 -I verify_app.py APP --objdump llvm-objdump --platform ios --minos 17.0 --sdk 27.0 --bundle-id ID --supported-platform iPhoneOS
Exit 0 only if every assertion holds; each failure is printed and the exit code is 1.
"""
import argparse, plistlib, re, subprocess, sys

a = argparse.ArgumentParser()
a.add_argument("app"); a.add_argument("--objdump", required=True)
for n in ("platform", "minos", "bundle-id", "supported-platform"): a.add_argument("--" + n, required=True)
a.add_argument("--capability", default="arm64", help="required UIRequiredDeviceCapabilities entry; empty to skip")
a.add_argument("--device-family", type=int, help="expected UIDeviceFamily [N] (iOS 1/2, tvOS 3); optional")
a.add_argument("--dylib", action="append", default=[], help="substring that must appear in the dylibs used (repeatable)")
a.add_argument("--sdk", help="expected LC_BUILD_VERSION sdk field (optional)"); a.add_argument("--arch", default="ARM64"); a = a.parse_args()

info = plistlib.load(open(f"{a.app}/Info.plist", "rb"))
exe = f"{a.app}/{info.get('CFBundleExecutable', '')}"
hdr = subprocess.run([a.objdump, "--macho", "--private-headers", exe], capture_output=True, text=True)
out = hdr.stdout
dyl = subprocess.run([a.objdump, "--macho", "--dylibs-used", exe], capture_output=True, text=True).stdout
bv = re.search(r"cmd LC_BUILD_VERSION\s+cmdsize \d+\s+platform (\S+)\s+sdk (\S+)\s+minos (\S+)", out)
checks = {
    "objdump exit 0": hdr.returncode == 0,
    f"cputype {a.arch}": re.search(r"^MH_MAGIC_64\s+" + a.arch + r"\s", out, re.M) is not None,
    "filetype EXECUTE": re.search(r"^MH_MAGIC_64\s+\S+\s+\S+\s+\S+\s+EXECUTE\s", out, re.M) is not None,
    "LC_MAIN present": "cmd LC_MAIN" in out,
    f"LC_BUILD_VERSION platform {a.platform}": bool(bv) and bv[1] == a.platform,
    f"LC_BUILD_VERSION minos {a.minos}": bool(bv) and bv[3] == a.minos,
    **({f"LC_BUILD_VERSION sdk {a.sdk}": bool(bv) and bv[2] == a.sdk} if a.sdk else {}),
    f"Info.plist CFBundleIdentifier {a.bundle_id}": info.get("CFBundleIdentifier") == a.bundle_id,
    f"Info.plist MinimumOSVersion {a.minos}": info.get("MinimumOSVersion") == a.minos,
    f"Info.plist CFBundleSupportedPlatforms [{a.supported_platform}]": info.get("CFBundleSupportedPlatforms") == [a.supported_platform],
    "Info.plist CFBundlePackageType APPL": info.get("CFBundlePackageType") == "APPL",
    **({f"Info.plist UIRequiredDeviceCapabilities has {a.capability}": a.capability in info.get("UIRequiredDeviceCapabilities", [])} if a.capability else {}),
    **({f"Info.plist UIDeviceFamily [{a.device_family}]": info.get("UIDeviceFamily") == [a.device_family]} if a.device_family else {}),
    **{f"dylib {d}": d in dyl for d in a.dylib},
}
print(f"build_version={bv.groups() if bv else None}")
for k, v in checks.items(): print(("ok   " if v else "FAIL ") + k)
sys.exit(0 if all(checks.values()) else 1)
