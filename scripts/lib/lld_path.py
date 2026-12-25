"""INIX-418: which ld64.lld links a target. Import with sys.path pointing at scripts/lib.

The prebuilt LLVM 23.1.3 ld64.lld stores 8-byte lazy pointers into the 4-byte slots of arm64_32 (lld/MachO/SyntheticSections.cpp, LazyPointerSection::writeTo), and the parallel section
writers race for the word it overwrites (docs/research/inix-406-watch-widget-reproducible.md). scripts/lld-arm64e builds an ld64.lld with the fix (lld-arm64_32.patch), exported as
INIX_LLD_ARM64E (scripts/lld-arm64e/provision.sh). arm64_32 links use it; every other target keeps the prebuilt linker, so their outputs do not change.
"""
import os


def ld64_lld(llvm_bin, target):
    """target: a clang/swiftc triple (arm64_32-apple-watchos10.0) or a bare architecture name."""
    if str(target).split("-")[0] != "arm64_32":
        return f"{llvm_bin}/ld64.lld"
    lld = os.environ.get("INIX_LLD_ARM64E")
    if not lld:
        raise SystemExit("INIX_LLD_ARM64E is not set: arm64_32 links need the ld64.lld of scripts/lld-arm64e (eval \"$(scripts/lld-arm64e/provision.sh WORK DOWNLOADS)\")")
    if not os.access(lld, os.X_OK):  # 10.INIX-565: a stale INIX_LLD_ARM64E made `clang --ld-path` fail with "invalid linker name", which looked like a failed link control
        raise SystemExit(f"INIX_LLD_ARM64E={lld} is not an executable file: rebuild it with scripts/lld-arm64e/build.sh or provision.sh")
    return lld
