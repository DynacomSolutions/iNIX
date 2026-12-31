#!/bin/bash
# Rebuild the patched SwiftPM `swift-build` driver (3.INIX-077 patches 0001 to 0011, 2.INIX-385) from pinned sources, twice, and compare sha256.
#   build_driver.sh WORK OUT
# WORK = scratch folder (emptied per build); OUT = result folder, gets swift-build-1, swift-build-2 and SHA256SUMS. Run under
# `systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M -p IOWeight=10`. Needs network for the clones and the pinned dependency fetch.
# Pins: swift-build and swift-package-manager tag swift-6.4.1-RELEASE (commits below), dependencies from swift-build-driver.Package.resolved
# (the root Package.resolved of the 3.INIX-077 SwiftPM tree, used with --force-resolved-versions). The binary embeds the build path (DWARF, the clang module cache hash, #filePath
# strings, resource bundle paths), and prefix maps do not reach all of it (2.INIX-407). So each build runs in its own folder WORK/b$i, bind-mounted at the fixed path $BM
# (default /mnt) inside a private user and mount namespace: the result does not depend on WORK. PATCH_MAX=NNNN applies only the patches up to that number (default: all).
set -eu
# 10.INIX-521 (scripts/intake/rebase.py): SWIFT_TAG rebuilds on a newer upstream tag (no commit check, dependencies re-resolved); BUILDS=1 skips the second, reproducibility build.
TAG=${SWIFT_TAG:-swift-6.4.1-RELEASE}; BUILDS=${BUILDS:-2}; FRV=--force-resolved-versions; [ "$TAG" = swift-6.4.1-RELEASE ] || FRV=
BM=${BM:-/mnt}; PATCH_MAX=${PATCH_MAX:-9999}
# 10.INIX-742: DRIVER_PATCHES = the patch numbers to apply, when set (the install is "0001 ... 0013 0020": 0020 is SwiftPM's, dynamic library product variants with
# INIX_DYNAMIC_PRODUCT_VARIANTS=1); 0003 and 0020 go to swift-package-manager, the rest to swift-build.
DRIVER_PATCHES=${DRIVER_PATCHES:-}
WORK=$1; OUT=$2; H=$(cd "$(dirname "$0")" && pwd)
D=${D:-${INIX_DATA:-$HOME/.inix}}
# SWIFT_BIN: the Swift 6.4.1 toolchain's bin folder (default the host's; scripts/ci/swiftpm-driver-inputs.sh passes the one it fetched)
. "$(dirname "$(realpath "$0")")/../ci/linux-host.sh"
export PATH=${SWIFT_BIN:-$D/downloads/swift-6.4.1/$swift_tree/usr/bin}:$PATH
# Without these the Swift module hash varies between identical builds (.swift_modhash, .debug_info, build-id): dictionary order per process, and input mtimes.
export SWIFT_DETERMINISTIC_HASHING=1 SOURCE_DATE_EPOCH=1700000000
SWB_COMMIT=495f7280b7d9a2eba9230d016c1b3d97bd10b2a6 SPM_COMMIT=f0065c5a061542acce0f3aa6394cc77c726c6577
mkdir -p "$WORK" "$OUT"; : > "$OUT/SHA256SUMS"
one() {  # runs inside the namespace, with WORK/b$i mounted at $BM
  B=$BM
  git clone -q -c advice.detachedHead=false --branch "$TAG" --depth 1 https://github.com/swiftlang/swift-build "$B/swift-build"
  git clone -q -c advice.detachedHead=false --branch "$TAG" --depth 1 https://github.com/swiftlang/swift-package-manager "$B/swift-package-manager"
  if [ "$TAG" = swift-6.4.1-RELEASE ]; then
    [ "$(git -C "$B/swift-build" rev-parse HEAD)" = $SWB_COMMIT ] && [ "$(git -C "$B/swift-package-manager" rev-parse HEAD)" = $SPM_COMMIT ] || { echo "tag moved"; exit 2; }
  fi
  for p in "$H"/patches/*.patch; do
    n=$(basename "$p"); [ "$((10#${n%%-*}))" -le "$((10#$PATCH_MAX))" ] || continue
    if [ -n "$DRIVER_PATCHES" ]; then case " $DRIVER_PATCHES " in *" ${n%%-*} "*) ;; *) continue ;; esac; fi
    case $n in 0003-*|0020-*) t=swift-package-manager;; *) t=swift-build;; esac
    git -C "$B/$t" apply "$p"
  done
  [ -z "$FRV" ] || cp "$H/swift-build-driver.Package.resolved" "$B/swift-package-manager/Package.resolved"
  # The Swift module hash covers input mtimes (as the clang module cache does, see offline-rebuild/cells.sh): pin every source and checkout to the epoch.
  (cd "$B/swift-package-manager" && swift package resolve $FRV) > "$WORK/resolve-$i.log" 2>&1
  find "$B" -exec touch -h -d "@$SOURCE_DATE_EPOCH" {} +
  # Memory-aware job cap (respects INIX_JOBS override, cgroup v2 limits, and /proc/meminfo).
  # DRIVER_SWIFT_FLAGS (10.INIX-742): extra `swift build` flags, e.g. the SQLite header folder in a CI pod (swiftpm-driver-inputs.sh); empty on the host
  JOBS=${INIX_JOBS:-${SWIFT_BUILD_JOBS:-$(python3 -I "$H/../ci/parallel_jobs.py" --mode build 2>/dev/null || echo 8)}}
  BUILD=(swift build -c release -j "$JOBS" --build-system native $FRV $DRIVER_SWIFT_FLAGS --product swift-build)
  (cd "$B/swift-package-manager" && "${BUILD[@]}") > "$WORK/build-$i.log" 2>&1
  # Pass 2: SwiftPM writes the module.modulemap of C targets during planning with the current time; Clang records that mtime in each .pcm, and the DWO ids and
  # .swift_modhash follow. Keep the generated modulemaps with the epoch as mtime, wipe the build products and the build database, and build again
  # (SwiftPM leaves a modulemap whose content is unchanged alone). Only this second build is kept.
  X=$B/swift-package-manager/.build
  (cd "$X/$linux_arch-unknown-linux-gnu" && find . -name '*.modulemap' -exec touch -h -d "@$SOURCE_DATE_EPOCH" {} + && find . -name '*.modulemap' -print0 | tar --null -T - --mtime="@$SOURCE_DATE_EPOCH" -cf "$WORK/modulemaps.tar")
  rm -rf "$X/$linux_arch-unknown-linux-gnu" "$X/build.db" "$X/release.yaml" "$X/plugin-tools.yaml"
  (cd "$X" && mkdir -p "$linux_arch-unknown-linux-gnu" && cd "$linux_arch-unknown-linux-gnu" && tar -xpf "$WORK/modulemaps.tar")
  (cd "$B/swift-package-manager" && "${BUILD[@]}") > "$WORK/build-$i-pass2.log" 2>&1
  cp "$B/swift-package-manager/.build/$linux_arch-unknown-linux-gnu/release/swift-build" "$OUT/swift-build-$i"
  (cd "$OUT" && sha256sum "swift-build-$i" >> SHA256SUMS)
}
DRIVER_SWIFT_FLAGS=${DRIVER_SWIFT_FLAGS:-}
export -f one; export linux_arch DRIVER_SWIFT_FLAGS TAG FRV WORK OUT H D BM PATCH_MAX DRIVER_PATCHES SWB_COMMIT SPM_COMMIT PATH SWIFT_DETERMINISTIC_HASHING SOURCE_DATE_EPOCH INIX_JOBS INIX_LINK_JOBS SWIFT_BUILD_JOBS
for i in $(seq "$BUILDS"); do
  rm -rf "$WORK/b$i"; mkdir -p "$WORK/b$i"
  # root in the first namespace only to mount; the second unshare maps back to the caller's uid, and the mount stays.
  # NO_NS=1 (a CI pod, which has no user namespaces): build in WORK/b$i itself; the binary then embeds that path instead of $BM
  if [ -n "${NO_NS:-}" ]; then i=$i BM=$WORK/b$i bash -c "set -eu; one"; continue; fi
  i=$i unshare --user --map-root-user --mount bash -c 'mount --bind "$WORK/b$i" "$BM" && exec unshare --user --map-user='"$(id -u)"' --map-group='"$(id -g)"' bash -c "set -eu; one"'
done
cat "$OUT/SHA256SUMS"
[ "$BUILDS" = 1 ] && { echo "SINGLE BUILD"; exit 0; }
[ "$(awk '{print $1}' "$OUT/SHA256SUMS" | sort -u | wc -l)" = 1 ] && echo "IDENTICAL" || { echo "DIFFER"; exit 1; }
