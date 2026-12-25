#!/bin/bash
# 3.INIX-356: Apple's lipo, otool and codesign on the real linked armv7, i386, ppc and ppc64 fixtures of macho_fixtures.py (cctools-port ld, committed in fixtures-inix-356/).
set -u
: "${INIX_REPO:?needs the repository path}"
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT; cd "$W" || exit 1
run() { echo "--- $*"; "$@" 2>&1; echo "rc=$?"; }
for f in thin32 thini386 fat32 fatbe be be64; do
  cp "$INIX_REPO/scripts/signing/fixtures-inix-356/$f.dylib" .
  echo "=== $f"
  run lipo -info $f.dylib
  run lipo -detailed_info $f.dylib
  run otool -hv -L $f.dylib
  case $f in be|be64) continue;; esac  # ppc: lipo and otool only
  run codesign --force --sign - $f.dylib
  run codesign --verify --strict --verbose=4 $f.dylib
  run lipo -info $f.dylib
done
