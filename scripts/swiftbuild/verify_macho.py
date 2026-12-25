#!/usr/bin/env python3 -I
"""Assert Mach-O properties of a Swift Build product (INIX-077).

  verify_macho.py BINARY --objdump llvm-objdump --platform ios --minos 17.0 [--sdk 27.0] [--arch ARM64]
Exit 0 only if every assertion holds. Unlike verify_app.py (INIX-007) there is no Info.plist: Swift Build
emits a bare executable plus the SwiftPM resource bundle, not an .app.
"""
import argparse, re, subprocess, sys

a = argparse.ArgumentParser()
a.add_argument("binary"); a.add_argument("--objdump", required=True)
a.add_argument("--platform", required=True); a.add_argument("--minos", required=True)
a.add_argument("--sdk"); a.add_argument("--arch", default="ARM64"); a = a.parse_args()

r = subprocess.run([a.objdump, "--macho", "--private-headers", a.binary], capture_output=True, text=True)
out = r.stdout
bv = re.search(r"cmd LC_BUILD_VERSION\s+cmdsize \d+\s+platform (\S+)\s+sdk (\S+)\s+minos (\S+)", out)
checks = {
    "objdump exit 0": r.returncode == 0,
    f"cputype {a.arch}": re.search(r"^MH_MAGIC_64\s+" + a.arch + r"\s", out, re.M) is not None,
    "filetype EXECUTE": re.search(r"^MH_MAGIC_64\s+\S+\s+\S+\s+\S+\s+EXECUTE\s", out, re.M) is not None,
    "LC_MAIN present": "cmd LC_MAIN" in out,
    f"LC_BUILD_VERSION platform {a.platform}": bool(bv) and bv[1] == a.platform,
    f"LC_BUILD_VERSION minos {a.minos}": bool(bv) and bv[3] == a.minos,
    **({f"LC_BUILD_VERSION sdk {a.sdk}": bool(bv) and bv[2] == a.sdk} if a.sdk else {}),
}
print(f"build_version={bv.groups() if bv else None}")
for k, v in checks.items():
    print(("ok   " if v else "FAIL ") + k)
sys.exit(0 if all(checks.values()) else 1)
