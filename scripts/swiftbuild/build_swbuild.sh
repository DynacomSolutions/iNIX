#!/bin/bash
# Rebuild the patched Swift Build command line tool (`swbuild`) and its build service from pinned sources, twice, and compare sha256 (INIX-420).
#   build_swbuild.sh WORK OUT
# Same recipe as build_driver.sh (fixed bind-mount path, epoch mtimes, two-pass modulemap pin, deterministic hashing), but the product is `swbuild` and
# `SWBBuildServiceBundle` of swift-build itself, without the SwiftPM tree. OUT gets swbuild-1/2, SWBBuildServiceBundle-1/2 and SHA256SUMS.
# SWB_PATCHES = patch numbers to apply (default: 0001 0002 and 0004 to 0019; 0003 is SwiftPM only. 10.INIX-564: 0011 gives LC_BUILD_VERSION the SDK version, 0012 reads the provisioning inputs of a real identity; 0013, the sorted-key plist writer, 0014, the slice architecture and LC_BUILD_VERSION reader of 3.INIX-553, 0015, the DeviceFamilies of 3.INIX-567, and 0016, entitlements only for executables and the Swift linker arguments of an ld64.lld -r link, 3.INIX-571, 0017, the Unicode encoding names of builtin-copyStrings on Linux, 4.INIX-574, 0018, ad hoc simulator signing as Xcode, 3.INIX-609, and 0019, provisioning inputs per bundle ID on top of 0012, 3.INIX-609).
# Run under `systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M -p IOWeight=10`. Needs network for the clone and the pinned dependency fetch.
set -eu
# 10.INIX-521 (scripts/intake/rebase.py): SWIFT_TAG rebuilds on a newer upstream tag (no commit check, dependencies re-resolved); BUILDS=1 skips the second, reproducibility build.
TAG=${SWIFT_TAG:-swift-6.4.1-RELEASE}; BUILDS=${BUILDS:-2}; FRV=--force-resolved-versions; [ "$TAG" = swift-6.4.1-RELEASE ] || FRV=
BM=${BM:-/mnt}; SWB_PATCHES=${SWB_PATCHES:-"0001 0002 0004 0005 0006 0007 0008 0009 0010 0011 0012 0013 0014 0015 0016 0017 0018 0019"}
WORK=$1; OUT=$2; H=$(cd "$(dirname "$0")" && pwd)
D=${D:-${INIX_DATA:-$HOME/.inix}}
# SWIFT_BIN (10.INIX-839): the Swift 6.4.1 toolchain's bin folder (default the host's; scripts/ci/swbuild-inputs.sh passes the one it fetched)
. "$(dirname "$(realpath "$0")")/../ci/linux-host.sh"
export PATH=${SWIFT_BIN:-$D/downloads/swift-6.4.1/$swift_tree/usr/bin}:$PATH
export SWIFT_DETERMINISTIC_HASHING=1 SOURCE_DATE_EPOCH=1700000000
SWB_COMMIT=495f7280b7d9a2eba9230d016c1b3d97bd10b2a6
mkdir -p "$WORK" "$OUT"; : > "$OUT/SHA256SUMS"
one() {  # runs inside the namespace, with WORK/b$i mounted at $BM
  B=$BM
  git clone -q -c advice.detachedHead=false --branch "$TAG" --depth 1 https://github.com/swiftlang/swift-build "$B/swift-build"
  [ "$TAG" != swift-6.4.1-RELEASE ] || [ "$(git -C "$B/swift-build" rev-parse HEAD)" = $SWB_COMMIT ] || { echo "tag moved"; exit 2; }
  for n in $SWB_PATCHES; do git -C "$B/swift-build" apply "$H"/patches/$n-*.patch; done
  [ -z "$FRV" ] || cp "$H/swbuild.Package.resolved" "$B/swift-build/Package.resolved"   # the pins `swift package resolve` gave on 2026-10-23 (swift-build has no Package.resolved of its own)
  (cd "$B/swift-build" && swift package resolve $FRV) > "$WORK/resolve-$i.log" 2>&1
  find "$B" -exec touch -h -d "@$SOURCE_DATE_EPOCH" {} +
  # SWB_SWIFT_FLAGS (10.INIX-839): extra `swift build` flags, e.g. the SQLite header folder in a CI pod (swbuild-inputs.sh); empty on the host
  JOBS=${INIX_JOBS:-${SWIFT_BUILD_JOBS:-$(python3 -I "$H/../ci/parallel_jobs.py" --mode build 2>/dev/null || echo 8)}}
  BUILD() { (cd "$B/swift-build" && swift build -c release -j "$JOBS" --build-system native $FRV $SWB_SWIFT_FLAGS --product "$1"); }
  BUILD swbuild > "$WORK/build-$i.log" 2>&1; BUILD SWBBuildServiceBundle >> "$WORK/build-$i.log" 2>&1
  # Pass 2 as in build_driver.sh: keep the generated modulemaps with the epoch as mtime, wipe products and database, build again.
  X=$B/swift-build/.build
  (cd "$X/$linux_arch-unknown-linux-gnu" && find . -name '*.modulemap' -exec touch -h -d "@$SOURCE_DATE_EPOCH" {} + && find . -name '*.modulemap' -print0 | tar --null -T - --mtime="@$SOURCE_DATE_EPOCH" -cf "$WORK/modulemaps.tar")
  rm -rf "$X/$linux_arch-unknown-linux-gnu" "$X/build.db" "$X/release.yaml" "$X/plugin-tools.yaml"
  (cd "$X" && mkdir -p "$linux_arch-unknown-linux-gnu" && cd "$linux_arch-unknown-linux-gnu" && tar -xpf "$WORK/modulemaps.tar")
  BUILD swbuild > "$WORK/build-$i-pass2.log" 2>&1; BUILD SWBBuildServiceBundle >> "$WORK/build-$i-pass2.log" 2>&1
  R=$X/$linux_arch-unknown-linux-gnu/release
  cp "$R/swbuild" "$OUT/swbuild-$i"; cp "$R/SWBBuildServiceBundle" "$OUT/SWBBuildServiceBundle-$i"
  (cd "$R" && find SwiftBuild_*.resources -type f -print0 | sort -z | xargs -0 sha256sum > "$OUT/bundles-$i.sums")
  (cd "$OUT" && sha256sum "swbuild-$i" "SWBBuildServiceBundle-$i" "bundles-$i.sums" >> SHA256SUMS)
}
SWB_SWIFT_FLAGS=${SWB_SWIFT_FLAGS:-}
export -f one; export linux_arch SWB_SWIFT_FLAGS TAG FRV WORK OUT H D BM SWB_PATCHES SWB_COMMIT PATH SWIFT_DETERMINISTIC_HASHING SOURCE_DATE_EPOCH INIX_JOBS INIX_LINK_JOBS SWIFT_BUILD_JOBS
for i in $(seq "$BUILDS"); do
  rm -rf "$WORK/b$i"; mkdir -p "$WORK/b$i"
  # NO_NS=1 (10.INIX-839, a CI pod, which has no user namespaces): build in WORK/b$i itself; the binaries then embed that path instead of $BM
  if [ -n "${NO_NS:-}" ]; then i=$i BM=$WORK/b$i bash -c "set -eu; one"; continue; fi
  i=$i unshare --user --map-root-user --mount bash -c 'mount --bind "$WORK/b$i" "$BM" && exec unshare --user --map-user='"$(id -u)"' --map-group='"$(id -g)"' bash -c "set -eu; one"'
done
cat "$OUT/SHA256SUMS"
[ "$BUILDS" = 1 ] && { echo "SINGLE BUILD"; exit 0; }
bad=0; for f in swbuild SWBBuildServiceBundle bundles; do
  [ "$(grep -E " $f-[12]" "$OUT/SHA256SUMS" | awk '{print $1}' | sort -u | wc -l)" = 1 ] || { echo "DIFFER: $f"; bad=1; }
done
[ $bad = 0 ] && echo "IDENTICAL" || exit 1
