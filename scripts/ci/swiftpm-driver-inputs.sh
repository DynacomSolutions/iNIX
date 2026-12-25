#!/bin/sh
# 10.INIX-742: the patched SwiftPM `swift-build` driver with patch 0020 (dynamic library product variants, as Xcode makes them when a test
# bundle and its host app link the same package product), as one registry artefact keyed by a hash of the recipe, build_driver.sh, the
# driver's patches and its pinned Package.resolved. The xcodeproj component of .github/actions/setup puts it over the swift-build of the
# pinned swift-build-relocatable (toolchains.lock); swbuild and SWBBuildServiceBundle stay the pinned ones.
# Usage: swiftpm-driver-inputs.sh key | exists | build | push | pull [DEST]   (ROOT = $INIX_SWIFTPM_DRIVER_ROOT, default $CI_SCRATCH/swiftpm-driver-inputs)
#   build  in a CI pod: the Swift 6.4.1 toolchain (sha256-pinned, as xcode-inputs.sh), then build_driver.sh once (BUILDS=1, NO_NS=1: a pod has no
#          user namespaces, so the build is not byte-identical to the host's; the patches and sources are), RUNPATH "$ORIGIN/lib:$ORIGIN" as
#          relocate_runpath.py gives the pinned copies; then the new driver is run beside the pinned swift-build-relocatable's lib/ (--version)
#   push   ROOT/swiftpm-driver/{swift-build,BUILDINFO} to ci/inix-swiftpm-driver-inputs:KEY (the CI push account of the org pool)
#   pull   restore swiftpm-driver/ to DEST (default ROOT/swiftpm-driver) and check swift-build against BUILDINFO
# Nothing Apple-made is in this artefact (swiftlang/swift-build and swift-package-manager, Apache 2.0).
set -eu
SELF=$(realpath "$0"); HERE=$(dirname "$SELF"); REPO=$(dirname "$(dirname "$HERE")"); SB=$REPO/scripts/swiftbuild
ROOT=${INIX_SWIFTPM_DRIVER_ROOT:-${CI_SCRATCH:-/tmp/ci}/swiftpm-driver-inputs}; NAME=inix-swiftpm-driver-inputs
. "$HERE/common.sh"
SWIFT_URL=https://download.swift.org/swift-6.4.1-release/ubuntu2404/swift-6.4.1-RELEASE/swift-6.4.1-RELEASE-ubuntu24.04.tar.gz
SWIFT_SHA=7d246c7114077ad01dba4ad897628446ada4c489d6c7dbcf39ae3f25cbe17e8b
# swiftc wants libncurses.so.6 and libtinfo.so.6, which the runner image lacks: the pins of xcode-inputs.sh (Debian, data.tar.xz)
NCURSES_URL=http://deb.debian.org/debian/pool/main/n/ncurses/libncurses6_6.4-4_amd64.deb
NCURSES_SHA=72300f09f02669c06c99b641ea795d52300ec7eb65eaccddf7bc3b72934f0ef5
TINFO_URL=http://deb.debian.org/debian/pool/main/n/ncurses/libtinfo6_6.4-4_amd64.deb
TINFO_SHA=072d908f38f51090ca28ca5afa3b46b2957dc61fe35094c0b851426859a49a51
# llbuild (SwiftPM's build database) includes sqlite3.h, which the runner image lacks (it has the library, libsqlite3.so.0, that the pinned
# swift-build and swbuild load). The headers of Debian 12's 3.40.1, older than any 3.4x the image carries, so every function they declare is there.
SQLITE_URL=http://deb.debian.org/debian/pool/main/s/sqlite3/libsqlite3-dev_3.40.1-2+deb12u2_amd64.deb
SQLITE_SHA=afb550eb103e717000a2c7adae2e06e3eebd2952bf7d243ae2f1ca8594307563
# the install's patch set (build_driver.sh: 0003 and 0020 to swift-package-manager, the rest to swift-build)
PATCHES="0001 0002 0003 0004 0005 0006 0007 0008 0009 0010 0011 0012 0013 0020"
key() { { hash_recipe_files "$SELF" "$HERE/common.sh"; cat "$SB/build_driver.sh" "$SB/relocate_runpath.py" "$SB/swift-build-driver.Package.resolved"; echo "$PATCHES"
          for n in $PATCHES; do cat "$SB"/patches/$n-*.patch; done; } | sha256sum | cut -c1-32; }

case "${1:-}" in
key) key ;;
exists) exists ;;
build)
  mkdir -p "$ROOT/dl"
  SW=$ROOT/swift; [ -x "$SW/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin/swift" ] || { get "$SWIFT_URL" "$SWIFT_SHA" "$ROOT/dl/swift.tgz"; untar "$ROOT/dl/swift.tgz" "$SW"; rm -f "$ROOT/dl/swift.tgz"; }
  SWB=$SW/swift-6.4.1-RELEASE-ubuntu24.04/usr
  # into lib/swift/linux, on the RUNPATH of every Swift tool, as xcode-inputs.sh does (the pod has no dpkg-deb: the .deb is read in Python)
  SWL=$SWB/lib/swift/linux
  for lib in "ncurses $NCURSES_URL $NCURSES_SHA" "tinfo $TINFO_URL $TINFO_SHA"; do
    set -- $lib
    if [ ! -s "$SWL/lib$1.so.6" ]; then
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
      [ -s "$SWL/lib$1.so.6" ]; rm -f "$ROOT/dl/$1.deb"
    fi
  done
  SQ=$ROOT/sysdeps; mkdir -p "$SQ/include" "$SQ/lib"
  if [ ! -s "$SQ/include/sqlite3.h" ]; then
    get "$SQLITE_URL" "$SQLITE_SHA" "$ROOT/dl/sqlite3-dev.deb"
    python3 -I -c '
import io, sys, tarfile
d = open(sys.argv[1], "rb").read(); i = 8   # an ar archive: 8-byte magic, then 60-byte member headers
while i < len(d):
    n = d[i:i+16].decode().strip(); s = int(d[i+48:i+58]); i += 60
    if n.startswith("data.tar"):
        t = tarfile.open(fileobj=io.BytesIO(d[i:i+s]))
        for h in ("sqlite3.h", "sqlite3ext.h"):
            open(sys.argv[2] + "/" + h, "wb").write(t.extractfile("./usr/include/" + h).read())
    i += s + (s & 1)
' "$ROOT/dl/sqlite3-dev.deb" "$SQ/include"
    [ -s "$SQ/include/sqlite3.h" ]; rm -f "$ROOT/dl/sqlite3-dev.deb"
  fi
  # the link names the image lacks (it has only the runtime libraries the pinned swift-build loads): libsqlite3.so, and libncurses.so (llbuild's
  # -lncurses), a linker script over libncursesw.so.6 and libtinfo.so.6 as Ubuntu's libncurses-dev writes it (setupterm is in libtinfo)
  lib() { l=$({ ldconfig -p || /sbin/ldconfig -p; } 2>/dev/null | awk -v n="$1" '$1 == n && /x86-64/ { print $NF; exit }')
          for c in /usr/lib/x86_64-linux-gnu/$1 /usr/lib64/$1 /usr/lib/$1; do [ -n "$l" ] || { [ -e "$c" ] && l=$c; }; done
          [ -n "$l" ] || { echo "swiftpm-driver: no $1 on this host" >&2; exit 1; }; echo "$l"; }
  sq=$(lib libsqlite3.so.0); nc=$(lib libncursesw.so.6); ti=$(lib libtinfo.so.6)
  ln -sf "$sq" "$SQ/lib/libsqlite3.so"; echo "INPUT($nc $ti)" > "$SQ/lib/libncurses.so"
  export CPATH=$SQ/include${CPATH:+:$CPATH} LIBRARY_PATH=$SQ/lib${LIBRARY_PATH:+:$LIBRARY_PATH}
  export DRIVER_SWIFT_FLAGS="-Xcc -I$SQ/include -Xcxx -I$SQ/include -Xlinker -L$SQ/lib"
  rm -rf "$ROOT/work" "$ROOT/out" "$ROOT/swiftpm-driver"
  SWIFT_BIN=$SWB/bin BUILDS=1 NO_NS=1 DRIVER_PATCHES="$PATCHES" bash "$SB/build_driver.sh" "$ROOT/work" "$ROOT/out" \
    || { for f in "$ROOT"/work/*.log; do echo "== $f"; tail -n 40 "$f"; done >&2; exit 1; }
  D=$ROOT/swiftpm-driver; mkdir -p "$D"
  python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import relocate_runpath as r
b = open(sys.argv[2], "rb").read(); open(sys.argv[3], "wb").write(r.set_runpath(b, r.NEW_RUNPATH))' "$SB" "$ROOT/out/swift-build-1" "$D/swift-build"
  chmod 555 "$D/swift-build"
  # it must start beside the pinned relocatable copy's lib/ (the Swift runtime), as the setup action runs it
  INIX_TOOLCHAINS_ROOT=$ROOT/tc sh "$HERE/toolchains-inputs.sh" pull swift-build-relocatable >&2
  T=$ROOT/tc/swift-build-relocatable; chmod -R u+w "$T"; cp "$D/swift-build" "$T/swift-build"
  "$T/swift-build" --version
  { echo "patches $PATCHES"; echo "sha256 $(sha256sum < "$D/swift-build" | cut -d' ' -f1)"; echo "runpath $(python3 -I "$SB/relocate_runpath.py" runpath "$D/swift-build")"; } > "$D/BUILDINFO"
  cat "$D/BUILDINFO"; rm -rf "$ROOT/work" "$ROOT/out" "$ROOT/tc" ;;
push) pack_push application/vnd.inix.swiftpm-driver.v1.tar+gzip swiftpm-driver ;;
pull)
  D=${2:-$ROOT/swiftpm-driver}
  if [ ! -f "$D/BUILDINFO" ] || [ "$(sed -n 's/^key //p' "$D/BUILDINFO")" != "$(key)" ]; then
    rm -rf "$ROOT/swiftpm-driver"; pull_unpack
    [ "$D" = "$ROOT/swiftpm-driver" ] || { rm -rf "$D"; mkdir -p "$(dirname "$D")"; mv "$ROOT/swiftpm-driver" "$D"; }
    echo "key $(key)" >> "$D/BUILDINFO"
  fi
  [ "$(sha256sum < "$D/swift-build" | cut -d' ' -f1)" = "$(sed -n 's/^sha256 //p' "$D/BUILDINFO")" ] || { echo "swiftpm-driver: swift-build does not match BUILDINFO" >&2; exit 1; }
  echo "$D" ;;
*) sed -n 2,12p "$0"; exit 2 ;;
esac
