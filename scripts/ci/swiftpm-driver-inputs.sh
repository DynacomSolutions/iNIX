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
. "$HERE/linux-host.sh"
. "$HERE/common.sh"
. "$HERE/swift-pod-prep.sh"
# llbuild (SwiftPM's build database) includes sqlite3.h, which the runner image lacks (it has the library, libsqlite3.so.0, that the pinned
# swift-build and swbuild load). The headers of Debian 12's 3.40.1, older than any 3.4x the image carries, so every function they declare is there.
# the install's patch set (build_driver.sh: 0003 and 0020 to swift-package-manager, the rest to swift-build)
PATCHES="0001 0002 0003 0004 0005 0006 0007 0008 0009 0010 0011 0012 0013 0020"
key() { { echo "$linux_arch"; hash_recipe_files "$SELF" "$HERE/common.sh" "$HERE/linux-host.sh" "$HERE/swift-pod-prep.sh"; cat "$SB/build_driver.sh" "$SB/relocate_runpath.py" "$SB/swift-build-driver.Package.resolved"; echo "$PATCHES"
          for n in $PATCHES; do cat "$SB"/patches/$n-*.patch; done; } | sha256sum | cut -c1-32; }

case "${1:-}" in
key) key ;;
exists) exists ;;
build)
  swift_pod_prep
  export DRIVER_SWIFT_FLAGS="$POD_SWIFT_FLAGS"
  rm -rf "$ROOT/work" "$ROOT/out" "$ROOT/swiftpm-driver"
  SWIFT_BIN=$SWB/bin BUILDS=1 NO_NS=1 DRIVER_PATCHES="$PATCHES" bash "$SB/build_driver.sh" "$ROOT/work" "$ROOT/out" \
    || { for f in "$ROOT"/work/*.log; do echo "== $f"; tail -n 40 "$f"; done >&2; exit 1; }
  D=$ROOT/swiftpm-driver; mkdir -p "$D"
  python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import relocate_runpath as r
b = open(sys.argv[2], "rb").read(); open(sys.argv[3], "wb").write(r.set_runpath(b, r.NEW_RUNPATH))' "$SB" "$ROOT/out/swift-build-1" "$D/swift-build"
  chmod 555 "$D/swift-build"
  if [ "$linux_arch" = aarch64 ]; then
    # The locked relocatable toolchain contains x86-64 binaries. Use this
    # build's resources and the runtime of the same native Swift release.
    cp -R "$ROOT/work/b1/swift-package-manager/.build/$linux_arch-unknown-linux-gnu/release"/SwiftPM_*.resources "$D/"
    LD_LIBRARY_PATH="$SWL" "$D/swift-build" --version
  else
    INIX_TOOLCHAINS_ROOT=$ROOT/tc sh "$HERE/toolchains-inputs.sh" pull swift-build-relocatable >&2
    T=$ROOT/tc/swift-build-relocatable; chmod -R u+w "$T"; cp "$D/swift-build" "$T/swift-build"
    "$T/swift-build" --version
  fi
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
