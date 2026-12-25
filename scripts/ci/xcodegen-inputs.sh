#!/bin/sh
# 10.INIX-781: XcodeGen of the setup action's tauri component with xcodeproj (scripts/tauri-apple/xcodegen.sh: the pinned 2.46.0 source, with the
# Swift runtime libraries it loads in libexec/lib on its RUNPATH $ORIGIN/lib), built once in CI and pushed as a small registry artefact, so a consumer job pulls it instead of building it (about
# 170 s a setup, cold and warm node alike, in consumer setup run 45054477176).
# Usage: xcodegen-inputs.sh key | exists | build | push | pull DEST     (ROOT = $INIX_XCODEGEN_ROOT, default $CI_SCRATCH/xcodegen-inputs, else $TMPDIR/ci/xcodegen-inputs, else /tmp/ci/xcodegen-inputs)
#   build  xcodegen.sh with the pinned Swift 6.4.1 (the PATH's swift when it is 6.4.1) into ROOT/xcodegen (bin/xcodegen, libexec/, libexec/lib/, BUILDINFO)
#   pull   restore that folder as DEST (the setup action gives INIX_HOME/$(xcodegen.sh --dir), so xcodegen.sh finds it built); exit 1 on a registry miss
set -eu
SELF=$(realpath "$0"); HERE=$(dirname "$SELF"); REPO=$(dirname "$(dirname "$HERE")"); TA=$REPO/scripts/tauri-apple
ROOT=${INIX_XCODEGEN_ROOT:-${CI_SCRATCH:-${TMPDIR:-/tmp}/ci}/xcodegen-inputs}; NAME=inix-xcodegen-inputs
SWIFT_URL=https://download.swift.org/swift-6.4.1-release/ubuntu2404/swift-6.4.1-RELEASE/swift-6.4.1-RELEASE-ubuntu24.04.tar.gz
SWIFT_SHA=7d246c7114077ad01dba4ad897628446ada4c489d6c7dbcf39ae3f25cbe17e8b
# swift wants libncurses.so.6 and libtinfo.so.6, which the runner image lacks: the pins of swiftpm-driver-inputs.sh (Debian, data.tar.xz)
NCURSES_URL=http://deb.debian.org/debian/pool/main/n/ncurses/libncurses6_6.4-4_amd64.deb
NCURSES_SHA=72300f09f02669c06c99b641ea795d52300ec7eb65eaccddf7bc3b72934f0ef5
TINFO_URL=http://deb.debian.org/debian/pool/main/n/ncurses/libtinfo6_6.4-4_amd64.deb
TINFO_SHA=072d908f38f51090ca28ca5afa3b46b2957dc61fe35094c0b851426859a49a51
. "$HERE/common.sh"
key() { { hash_recipe_files "$SELF" "$HERE/common.sh"; cat "$TA/xcodegen.sh"; } | sha256sum | cut -c1-32; }
check() {  # DIR: the binary matches BUILDINFO, loads every Swift runtime library from DIR/libexec/lib, and runs
  [ "$(sha256sum "$1/libexec/xcodegen" | cut -d' ' -f1)" = "$(sed -n 's/^sha256 //p' "$1/BUILDINFO")" ] || { echo "xcodegen-inputs: libexec/xcodegen does not match BUILDINFO" >&2; return 1; }
  l=$(cd "$1/libexec/lib" && pwd -P)
  bad=$(ldd "$1/libexec/xcodegen" 2>&1 | grep -E 'not found|libswift|libFoundation|lib_Foundation|libdispatch|libBlocksRuntime' | grep -vF "=> $l/" || true)
  [ -z "$bad" ] || { echo "xcodegen-inputs: libexec/xcodegen loads libraries from outside libexec/lib:" >&2; echo "$bad" >&2; return 1; }
  "$1/bin/xcodegen" --version 2>/dev/null | grep -q 'Version: ' || { echo "xcodegen-inputs: bin/xcodegen does not run" >&2; return 1; }
}

case "${1:-}" in
key) key ;;
exists) exists ;;
build)
  rm -rf "$ROOT/xcodegen" "$ROOT/out"; mkdir -p "$ROOT/dl" "$ROOT/out"
  if swift --version 2>/dev/null | grep -q 'Swift version 6\.4\.1 '; then SWB=$(dirname "$(command -v swift)")
  else
    SW=$ROOT/swift; SWB=$SW/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin
    [ -x "$SWB/swift" ] || { get "$SWIFT_URL" "$SWIFT_SHA" "$ROOT/dl/swift.tgz"; untar "$ROOT/dl/swift.tgz" "$SW"; rm -f "$ROOT/dl/swift.tgz"; }
    # into lib/swift/linux, on the RUNPATH of every Swift tool, as swiftpm-driver-inputs.sh does (the .deb is read in Python: no dpkg-deb needed)
    SWL=$SW/swift-6.4.1-RELEASE-ubuntu24.04/usr/lib/swift/linux
    for lib in "ncurses $NCURSES_URL $NCURSES_SHA" "tinfo $TINFO_URL $TINFO_SHA"; do
      set -- $lib
      [ -s "$SWL/lib$1.so.6" ] && continue
      get "$2" "$3" "$ROOT/dl/$1.deb"
      python3 -I -c '
import io, sys, tarfile
d = open(sys.argv[1], "rb").read(); i = 8   # an ar archive: 8-byte magic, then 60-byte member headers
while i < len(d):
    n = d[i:i+16].decode().strip(); s = int(d[i+48:i+58]); i += 60
    if n.startswith("data.tar"):
        t = tarfile.open(fileobj=io.BytesIO(d[i:i+s]))
        m = [m for m in t if m.isfile() and "/" + sys.argv[3] + ".so.6." in m.name][0]
        open(sys.argv[2] + "/" + sys.argv[3] + ".so.6", "wb").write(t.extractfile(m).read())
    i += s + (s & 1)
' "$ROOT/dl/$1.deb" "$SWL" "lib$1"
      [ -s "$SWL/lib$1.so.6" ] || { echo "xcodegen-inputs: lib$1.so.6 not found in $2" >&2; exit 1; }
    done
  fi
  b=$(PATH="$SWB:$PATH" XCODEGEN_RPATH=1 sh "$TA/xcodegen.sh" "$ROOT/out")
  mv "$(dirname "$b")" "$ROOT/xcodegen"
  # the Swift runtime libraries that ldd resolves into the toolchain (all of them, the indirect ones too), next to the binary
  tc=$(cd "$SWB/.." && pwd -P); mkdir -p "$ROOT/xcodegen/libexec/lib"
  for f in $(LD_LIBRARY_PATH="$tc/lib/swift/linux" ldd "$ROOT/xcodegen/libexec/xcodegen" | awk '$2 == "=>" {print $3}'); do
    case "$(realpath "$f")" in "$tc"/*) cp -L "$f" "$ROOT/xcodegen/libexec/lib/" ;; esac
  done
  echo "sha256 $(sha256sum "$ROOT/xcodegen/libexec/xcodegen" | cut -d' ' -f1)" > "$ROOT/xcodegen/BUILDINFO"; echo "key $(key)" >> "$ROOT/xcodegen/BUILDINFO"
  check "$ROOT/xcodegen"
  "$ROOT/xcodegen/bin/xcodegen" --version
  rm -rf "$ROOT/out" "$ROOT/swift" "$ROOT/dl" ;;
push) pack_push application/vnd.inix.xcodegen-inputs.v1.tar+gzip xcodegen ;;
pull)
  D=${2:?usage: xcodegen-inputs.sh pull DEST}
  if [ -x "$D/bin/xcodegen" ] && grep -q "^key $(key)\$" "$D/BUILDINFO" 2>/dev/null; then exit 0; fi
  mkdir -p "$ROOT/pull"; oras pull --plain-http "$(REF)" -o "$ROOT/pull" >&2 || { rm -rf "$ROOT/pull"; exit 1; }
  rm -rf "$D.new"; mkdir -p "$D.new"; tar -xzf "$ROOT/pull/bundle.tgz" -C "$D.new"; rm -rf "$ROOT/pull"
  check "$D.new/xcodegen" || { rm -rf "$D.new"; exit 1; }
  rm -rf "$D"; mv "$D.new/xcodegen" "$D"; rm -rf "$D.new" ;;
*) sed -n 2,8p "$0"; exit 2 ;;
esac
