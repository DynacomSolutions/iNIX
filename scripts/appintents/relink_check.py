#!/usr/bin/env python3
"""4.INIX-406: relink the watchOS (arm64_32) Widget N times from the objects of an ext_run.py work directory and count the distinct outputs.

  python3 -I scripts/appintents/relink_check.py --downloads DIR --obj-dir WORK/watchos [-n 100] [--stock]
With the ld64.lld of ext_run.py (INIX_LLD_ARM64E, scripts/lib/lld_path.py) every parallel link must give the same bytes. --stock links with the prebuilt LLVM ld64.lld and shows the lld race (several outputs; they differ in 4 bytes of __data and in LC_UUID).
Needs the Xcode 27 SDK, LLVM 23.1.3 and the Widget.o and shim.o that ext_run.py leaves in its work directory. Exit 0 if the outcome is as expected.
"""
import argparse, hashlib, os, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))
from lld_path import ld64_lld

TRIPLE = "arm64_32-apple-watchos10.0"


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--downloads", required=True); ap.add_argument("--obj-dir", required=True); ap.add_argument("-n", type=int, default=100); ap.add_argument("--stock", action="store_true")
    a = ap.parse_args(); DL = os.path.abspath(a.downloads); O = os.path.abspath(a.obj_dir); LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"; S = f"{DL}/xcode-27-cirrus/sdks/WatchOS.platform/Developer/SDKs/WatchOS.sdk"
    env = {k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}; seen = {}
    with tempfile.TemporaryDirectory(dir=os.path.dirname(O)) as t:
        for i in range(a.n):
            out = f"{t}/Widget"  # same file name each time: ld64.lld hashes it into LC_UUID
            subprocess.run([f"{LLVM}/clang", "-target", TRIPLE, "-isysroot", S, f"--ld-path={LLVM + '/ld64.lld' if a.stock else ld64_lld(LLVM, TRIPLE)}", "-mlinker-version=1000", f"{O}/Widget.o", f"{O}/shim.o", f"-L{S}/usr/lib/swift",
                            "-fapplication-extension", "-Wl,-e,_NSExtensionMain", "-framework", "Foundation", "-framework", "SwiftUI", "-framework", "WidgetKit", "-o", out],
                           check=True, env=env, capture_output=True)
            seen[hashlib.sha256(open(out, "rb").read()).hexdigest()] = seen.get(hashlib.sha256(open(out, "rb").read()).hexdigest(), 0) + 1
    print(f"{a.n} links, {'prebuilt lld' if a.stock else 'patched lld'}: {len(seen)} distinct output(s)", *(f"{h} x{c}" for h, c in sorted(seen.items())), sep="\n  ")
    return 0 if (len(seen) > 1 if a.stock else len(seen) == 1) else 1


if __name__ == "__main__":
    sys.exit(main())
