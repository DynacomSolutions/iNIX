#!/bin/bash
# 4.INIX-627: the watch567.py bundle cells of one Xcode lane, built with that lane's own SDK set, so that the compare sees the lane's DT* keys and WatchKit stub.
#   watch567_lane.sh LANE TREE WORK [CELLS]
# LANE: 26 or 27. TREE: the extracted Cirrus tree under $INIX_DOWNLOADS (xcode-26-cirrus = Xcode 26.0 17A324, xcode-27.0-cirrus = Xcode 27.0 27A266a;
# see scripts/sdk/xcode_images.py). WORK: writes WORK/lane-TREE (SDK bundle and developer directory, mostly symlinks) and WORK/linux/LANE (watch567.py build).
# CELLS: default the four bundle cells (ib-*, assets-*).
# Env: INIX_DOWNLOADS (the downloads folder), INIX_TOOLCHAINS (swift-build-patched, viraptor-actool). Same tools as 3.INIX-568's lane bundles:
# darwin_bundle.py --tree for a base of the lane's own SDKs (27.0 uses the installed ~/.swiftpm bundle), make_swift_sdk.py, make_developer_dir.py --standins.
set -euo pipefail
LANE=$1 T=$2 W=$3 CELLS=${4:-ib-watchsimulator,ib-watchos,assets-watchsimulator,assets-watchos}
R=$(cd "$(dirname "$0")/../.." && pwd); DL=${INIX_DOWNLOADS:?}; TC=${INIX_TOOLCHAINS:?}
X=$DL/$T L=$W/lane-$T
HOSTBIN=$DL/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin
. "$(dirname "$(realpath "$0")")/../ci/linux-host.sh"
RCS=$DL/rcodesign-0.29.0/$rcs_tree/rcodesign BS=$DL/llvm-23.1.3/$llvm_tree/bin/llvm-bitcode-strip
[ -f "$X/meta/version.plist" ] && [ -d "$X/sdks" ] || { echo "watch567_lane: $X has no meta/version.plist or sdks" >&2; exit 2; }
rm -rf "$L"; mkdir -p "$L"; cd /
if [ "$T" = xcode-27-cirrus ] || [ "$T" = xcode-27.0-cirrus ]; then BASE=$HOME/.swiftpm/swift-sdks/darwin.artifactbundle
else
  mkdir -p "$L/dl"; ln -s "$X" "$L/dl/$T"; ln -s "$DL/llvm-23.1.3" "$L/dl/llvm-23.1.3"
  python3 -I "$R/scripts/ci/darwin_bundle.py" --downloads "$L/dl" --out "$L/base.artifactbundle" --tree "$T" --clang-include "$HOSTBIN/../lib/clang/21/include"
  ln -s "$HOME/.swiftpm/swift-sdks/darwin.artifactbundle/OpenAppleMacrosServer" "$L/base.artifactbundle/OpenAppleMacrosServer"; BASE=$L/base.artifactbundle
fi
python3 -I "$R/scripts/swiftbuild/make_swift_sdk.py" --bundle "$BASE" --host-clang-resource-dir "$HOSTBIN/../lib/clang/21" --out "$L/sdks/darwin.artifactbundle" --xcode-sdks "$X/sdks" >/dev/null
python3 -I "$R/scripts/swiftbuild/make_developer_dir.py" --bundle "$L/sdks/darwin.artifactbundle" --out "$L/dev" --standins --viraptor "$TC/viraptor-actool/actool" \
  --rcodesign "$RCS" --bitcode-strip "$BS" --xcode-sdks "$X/sdks" --xcode-version-plist "$X/meta/version.plist" >/dev/null
export SWBUILD=$TC/swift-build-patched/swbuild HOSTBIN DEV=$L/dev INIX_RCODESIGN=$RCS INIX_BITCODE_STRIP=$BS INIX_VIRAPTOR_ACTOOL=$TC/viraptor-actool/actool XCODE_VERSION_PLIST=$X/meta/version.plist
python3 -I "$R/scripts/xcodeproj-ingest/watch567.py" build --lane "$LANE" --work "$W/linux" --sdks "$L/sdks" --cells "$CELLS" \
  --ro "$HOME/.swiftpm/swift-sdks" --ro "$DL" --ro "$TC" --ro "$L"
