#!/usr/bin/env python3 -I
"""INIX-090: compare the external symbols of the built libraries with a reference tree (read-only oracle, not redistributed).

  compare_symbols.py --llvm-bin BIN --built WORK/install --reference-swift DIR/usr/lib/swift --reference-rt DIR/usr/lib/clang/17.0.0/lib/darwin
The reference is the Xcode 26 toolchain extraction behind the INIX-077 Swift SDK bundle. Per library and for arm64 it prints counts of defined
external symbols and the symbols present on only one side (mangled names; archive member lines are ignored).
"""
import argparse, subprocess


def syms(llvm, path, arch="arm64"):
    out = subprocess.run([f"{llvm}/llvm-nm", "-arch", arch, "--defined-only", "--extern-only", path], capture_output=True, text=True).stdout
    return {l.split()[-1] for l in out.splitlines() if l.strip() and not l.rstrip().endswith(":") and "(" not in l.split()[-1]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--llvm-bin", required=True); ap.add_argument("--built", required=True); ap.add_argument("--reference-swift", required=True); ap.add_argument("--reference-rt", required=True)
    ap.add_argument("--clang-major", default="21"); a = ap.parse_args()
    pairs = [(f"swift/iphoneos/libswiftCompatibility{n}.a", f"{a.built}/usr/lib/swift/iphoneos/libswiftCompatibility{n}.a", f"{a.reference_swift}/iphoneos/libswiftCompatibility{n}.a") for n in ("50", "51", "56", "Concurrency", "DynamicReplacements", "Packs")]
    pairs += [(f"rt/{n}", f"{a.built}/usr/lib/clang/{a.clang_major}/lib/darwin/libclang_rt.{n}.a", f"{a.reference_rt}/libclang_rt.{n}.a") for n in ("osx", "iossim", "profile_osx", "profile_iossim")]
    for name, mine, ref in pairs:
        m, r = syms(a.llvm_bin, mine), syms(a.llvm_bin, ref)
        print(f"{name}: built {len(m)}, reference {len(r)}, only reference {len(r - m)}, only built {len(m - r)}")
        for tag, d in (("only reference", r - m), ("only built", m - r)):
            if d: print(f"  {tag}: {', '.join(sorted(d)[:6])}{' ...' if len(d) > 6 else ''}")

if __name__ == "__main__":
    main()
