#!/usr/bin/env python3 -I
"""Linux `bitcode_strip` stand-in (3.INIX-150): the one form Swift Build's swift-stdlib-tool runs, `bitcode_strip SRC -r -o DST`.

A file without a `__LLVM` segment is copied byte for byte (removing nothing is the identity), or left alone when SRC is DST. Apple's back-deployment libraries (for example
libswift_Concurrency.dylib, 7 MB of bitcode in a 7.7 MB file) do carry one, and `llvm-bitcode-strip -r` (LLVM's objcopy, `INIX_BITCODE_STRIP` or on PATH)
removes it and rewrites the load commands and LINKEDIT. The result keeps the old code signature blob; the copy is re-signed by swift-stdlib-tool afterwards.
No llvm-bitcode-strip and a file with bitcode: explicit error. Other command lines are refused.
"""
import os, shutil, subprocess, sys

HEADER_SCAN = 1 << 20  # load commands of a Mach-O sit right after the header; 1 MiB covers any real table


def run(argv):
    if len(argv) != 5 or argv[2] != "-r" or argv[3] != "-o":
        sys.exit("bitcode_strip stand-in: only `bitcode_strip SRC -r -o DST` is supported")
    src, dst = argv[1], argv[4]
    try:
        with open(src, "rb") as f:
            head = f.read(HEADER_SCAN)
    except OSError as e:
        sys.exit(f"bitcode_strip stand-in: cannot read {src}: {e.strerror}")
    if b"__LLVM\0" not in head:
        # in place (PbxCp after its strip, 3.INIX-655: SRC is DST) there is nothing to do
        if not (os.path.exists(dst) and os.path.samefile(src, dst)): shutil.copyfile(src, dst); shutil.copymode(src, dst)
        return
    tool = os.environ.get("INIX_BITCODE_STRIP") or shutil.which("llvm-bitcode-strip")
    if not tool or not os.access(tool, os.X_OK):
        sys.exit(f"bitcode_strip stand-in: {src} has a __LLVM (bitcode) segment and INIX_BITCODE_STRIP does not point to llvm-bitcode-strip")
    r = subprocess.run([tool, "-r", src, "-o", dst], capture_output=True, text=True)
    if r.returncode:
        if os.path.exists(dst): os.remove(dst)
        sys.exit(f"bitcode_strip stand-in: llvm-bitcode-strip failed on {src}: {r.stderr.strip()}")
    shutil.copymode(src, dst)


if __name__ == "__main__":
    run(sys.argv)
