#!/bin/bash
# 10.INIX-941: the second slice is arm64e, not x86_64 (iNIX makes arm64 Apple targets only); the oracle is about the fat and fat64 container shapes, not the CPU.
# 3.INIX-355 (and 3.INIX-387 at the end): Apple's codesign and lipo on fat, fat64 and hidden-arm64 executables built here. Shows what Apple's codesign does with the shapes
# rcodesign 0.29.0 cannot sign (fat64 signs fine; a hidden arm64 entry is rejected) and that the Linux stand-in's detection finds them.
set -u
: "${INIX_REPO:?needs the repository path}"
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT; cd "$W" || exit 1
run() { echo "--- $*"; "$@" 2>&1; echo "rc=$?"; }
echo 'int main(void){return 0;}' > fx.c
clang -arch arm64 -o a.bin fx.c && clang -arch arm64e -o x.bin fx.c || exit 1
lipo -create a.bin x.bin -output fat.bin
lipo -create -fat64 a.bin x.bin -output fat64.bin
# Apple lipo 26.0 accepts -hideARM64 but wrote nfat_arch 2 here (nothing hidden: run 39681849333), so the hidden entry comes from hide_arm64() (3.INIX-229), which Apple's tools then read
python3 -I - "$INIX_REPO/scripts/swiftbuild/standins" <<'PY' || exit 1
import sys; sys.path.insert(0, sys.argv[1]); import macho_fixtures as m
for src, dst in (("fat.bin", "hidden.bin"), ("fat64.bin", "hidden64.bin")): open(dst, "wb").write(m.hide_arm64(open(src, "rb").read()))
PY
# Apple's own hidden entry: lipo -hideARM64 on armv7 + arm64 static executables (no SDK libraries needed), if the toolchain still links armv7
SDK=$(xcrun --sdk iphoneos --show-sdk-path 2>/dev/null)
F="fat fat64 hidden hidden64"
if clang -target armv7-apple-ios10.0 -isysroot "$SDK" -nostdlib -static -Wl,-e,_main -o v7.bin fx.c 2>&1 &&
   clang -target arm64-apple-ios10.0 -isysroot "$SDK" -nostdlib -static -Wl,-e,_main -o a64.bin fx.c 2>&1 &&
   lipo -create -hideARM64 v7.bin a64.bin -output applehidden.bin 2>&1; then F="$F applehidden"; else echo "no armv7 + arm64 pair from this toolchain"; fi
for f in $F; do
  echo "=== $f"
  run lipo -archs $f.bin
  run lipo -detailed_info $f.bin
  echo "header $(xxd -l 8 -p $f.bin) entries $(xxd -s 8 -l 96 -p $f.bin | tr -d '\n')"
  cp $f.bin $f.signed.bin
  run codesign --force --sign - $f.signed.bin
  run codesign --verify --strict --verbose=4 $f.signed.bin
  run lipo -archs $f.signed.bin
  # the stand-in with an rcodesign that does nothing: exit 1 means it refused the file, exit 0 means it would pass it to rcodesign
  INIX_RCODESIGN=/usr/bin/true run python3 -I "$INIX_REPO/scripts/swiftbuild/standins/codesign.py" --force --sign - $f.bin
done

# 3.INIX-387: a fat64 file signed on Linux by the stand-in with rcodesign 0.29.0 (slices signed apart, fat64 header written again), taken from the repository as it is.
# Finding of the runs: Apple's codesign does not read fat64 as Mach-O. `codesign --force --sign -` leaves the bytes unchanged and writes the com.apple.cs.* extended
# attributes, and --verify on a fat64 file without them says "code object is not signed at all", also for slices that Apple itself signed. So the oracle checks what Apple can read:
# lipo, and codesign on each thin slice and on a 32-bit fat file made from the Linux-signed slices; the fat64 verify result is printed as it is.
echo "=== linux-signed fat64 (3.INIX-387)"
L="$INIX_REPO/docs/research/artifacts/inix-387/fat64-signed.dylib"
shasum -a 256 "$L"; echo "header $(xxd -l 8 -p "$L") entries $(xxd -s 8 -l 64 -p "$L" | tr -d '\n')"
run lipo -info "$L"
run lipo -archs "$L"
run codesign --verify --strict -vvv "$L"
# the Linux-signed artefact (3.INIX-387) holds arm64 and x86_64 slices; the slices are read from it as they are
LA=$(lipo -archs "$L")
for a in $LA; do lipo "$L" -thin $a -output t.$a.bin; run codesign --verify --strict -vvv t.$a.bin; run codesign -d -vvv t.$a.bin; done
lipo -create $(for a in $LA; do echo t.$a.bin; done) -output t.fat.bin; run codesign --verify --strict -vvv t.fat.bin
run lipo -archs t.fat.bin
# Apple's own route to fat64: sign thin slices with Apple codesign, join with lipo -fat64, verify
for a in arm64e arm64; do lipo fat64.bin -thin $a -output d.$a.bin; codesign --force --sign - d.$a.bin; done
lipo -create -fat64 d.arm64e.bin d.arm64.bin -output apple.fat64.bin; run codesign --verify --strict -vvv apple.fat64.bin
# what Apple codesign --force does to a fat64 file: bytes unchanged, signature in extended attributes
cp apple.fat64.bin x.bin; shasum -a 256 x.bin; run xattr x.bin; run codesign --force --sign - x.bin; shasum -a 256 x.bin; run xattr x.bin; run codesign --verify --strict -vvv x.bin
