#!/bin/sh
# 10.INIX-839: Swift Build's `swbuild` and `SWBBuildServiceBundle` with patches 0018 and 0019 (3.INIX-846) and patch 0021 (the __swift5_entry section of a Mach-O slice read without
# Darwin APIs, which the Debug debug-dylib split of an app needs), as one registry artefact keyed by a hash of the recipe, build_swbuild.sh, the
# patches and the pinned Package.resolved. The xcodeproj component of .github/actions/setup puts both over the pinned swift-build-relocatable
# (toolchains.lock), as it puts the SwiftPM driver of swiftpm-driver-inputs.sh (10.INIX-742); the lock, its lib/ and its resources stay the pinned ones.
# Usage: swbuild-inputs.sh key | exists | build | push | pull [DEST]   (ROOT = $INIX_SWBUILD_ROOT, default $CI_SCRATCH/swbuild-inputs)
#   build  in a CI pod: the Swift 6.4.1 toolchain (swift-pod-prep.sh, the pins of swiftpm-driver-inputs.sh), then build_swbuild.sh once (BUILDS=1,
#          NO_NS=1: a pod has no user namespaces, so the build is not byte-identical to the host's; the patches and sources are), RUNPATH
#          "$ORIGIN/lib:$ORIGIN" as relocate_runpath.py gives the pinned copies; then both are started beside the pinned swift-build-relocatable's
#          lib/ (--help), and the build's resource folders are compared with the pinned ones (0018, 0019 and 0021 change code only)
#   push   ROOT/swbuild/{swbuild,SWBBuildServiceBundle,BUILDINFO} to ci/inix-swbuild-inputs:KEY (the CI push account of the org pool)
#   pull   restore swbuild/ to DEST (default ROOT/swbuild) and check both binaries against BUILDINFO
# Nothing Apple-made is in this artefact (swiftlang/swift-build, Apache 2.0).
set -eu
SELF=$(realpath "$0"); HERE=$(dirname "$SELF"); REPO=$(dirname "$(dirname "$HERE")"); SB=$REPO/scripts/swiftbuild
ROOT=${INIX_SWBUILD_ROOT:-${CI_SCRATCH:-/tmp/ci}/swbuild-inputs}; NAME=inix-swbuild-inputs
. "$HERE/linux-host.sh"
. "$HERE/common.sh"
. "$HERE/swift-pod-prep.sh"
# the pinned swift-build-relocatable's patch set (toolchains.lock 8d48bb7a, 4.INIX-608: 0001, 0002, 0004 to 0017), 3.INIX-846: 0018 and 0019 (simulator
# signing as Xcode and provisioning inputs per bundle ID, 3.INIX-609), so the list is build_swbuild.sh's default list; plus 0021. 0003 and 0020 are SwiftPM's.
# Cell xcodeproj-ingest-simsign846-selftest checks the list, consumer-setup's "Simulator signing as Xcode" step the behaviour of 0018.
PATCHES="0001 0002 0004 0005 0006 0007 0008 0009 0010 0011 0012 0013 0014 0015 0016 0017 0018 0019 0021"
BINS="swbuild SWBBuildServiceBundle"
key() { { echo "$linux_arch"; hash_recipe_files "$SELF" "$HERE/common.sh" "$HERE/linux-host.sh" "$HERE/swift-pod-prep.sh"; cat "$SB/build_swbuild.sh" "$SB/relocate_runpath.py" "$SB/swbuild.Package.resolved"; echo "$PATCHES"
          for n in $PATCHES; do cat "$SB"/patches/$n-*.patch; done; } | sha256sum | cut -c1-32; }

case "${1:-}" in
key) key ;;
exists) exists ;;
build)
  swift_pod_prep
  rm -rf "$ROOT/work" "$ROOT/out" "$ROOT/swbuild"
  SWIFT_BIN=$SWB/bin BUILDS=1 NO_NS=1 SWB_PATCHES="$PATCHES" SWB_SWIFT_FLAGS="$POD_SWIFT_FLAGS" bash "$SB/build_swbuild.sh" "$ROOT/work" "$ROOT/out" \
    || { for f in "$ROOT"/work/*.log; do echo "== $f"; tail -n 40 "$f"; done >&2; exit 1; }
  D=$ROOT/swbuild; mkdir -p "$D"
  for b in $BINS; do
    python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import relocate_runpath as r
b = open(sys.argv[2], "rb").read(); open(sys.argv[3], "wb").write(r.set_runpath(b, r.NEW_RUNPATH))' "$SB" "$ROOT/out/$b-1" "$D/$b"
    chmod 555 "$D/$b"
  done
  if [ "$linux_arch" = aarch64 ]; then
    T=$D
    cp -R "$ROOT/work/b1/swift-build/.build/$linux_arch-unknown-linux-gnu/release"/SwiftBuild_*.resources "$T/"
    ln -s "$SWL" "$T/lib"
  else
    # Check that the overlay still works with the locked x86-64 runtime.
    INIX_TOOLCHAINS_ROOT=$ROOT/tc sh "$HERE/toolchains-inputs.sh" pull swift-build-relocatable >&2
    T=$ROOT/tc/swift-build-relocatable; chmod -R u+w "$T"
    for b in $BINS; do cp "$D/$b" "$T/$b"; done
    python3 -I "$SB/relocate_runpath.py" check "$T"
  fi
  "$T/swbuild" --help > /dev/null 2>&1; "$T/SWBBuildServiceBundle" --help < /dev/null 2>&1 | grep -q "Swift Build Build Service"
  (cd "$T" && find SwiftBuild_*.resources -type f -print0 | sort -z | xargs -0 sha256sum) > "$ROOT/pinned.sums"
  cmp "$ROOT/pinned.sums" "$ROOT/out/bundles-1.sums" || { diff "$ROOT/pinned.sums" "$ROOT/out/bundles-1.sums" >&2; echo "swbuild: the build's resources differ from the pinned ones" >&2; exit 1; }
  if [ "$linux_arch" = aarch64 ]; then rm "$T/lib"; fi
  { echo "patches $PATCHES"; for b in $BINS; do echo "sha256 $b $(sha256sum < "$D/$b" | cut -d' ' -f1)"; done
    echo "runpath $(python3 -I "$SB/relocate_runpath.py" runpath "$D/swbuild")"; } > "$D/BUILDINFO"
  cat "$D/BUILDINFO"; rm -rf "$ROOT/work" "$ROOT/out" "$ROOT/tc" "$ROOT/pinned.sums" ;;
push) pack_push application/vnd.inix.swbuild.v1.tar+gzip swbuild ;;
pull)
  D=${2:-$ROOT/swbuild}
  if [ ! -f "$D/BUILDINFO" ] || [ "$(sed -n 's/^key //p' "$D/BUILDINFO")" != "$(key)" ]; then
    rm -rf "$ROOT/swbuild"; pull_unpack
    [ "$D" = "$ROOT/swbuild" ] || { rm -rf "$D"; mkdir -p "$(dirname "$D")"; mv "$ROOT/swbuild" "$D"; }
    echo "key $(key)" >> "$D/BUILDINFO"
  fi
  for b in $BINS; do
    [ "$(sha256sum < "$D/$b" | cut -d' ' -f1)" = "$(sed -n "s/^sha256 $b //p" "$D/BUILDINFO")" ] || { echo "swbuild: $b does not match BUILDINFO" >&2; exit 1; }
  done
  echo "$D" ;;
*) sed -n 2,13p "$0"; exit 2 ;;
esac
