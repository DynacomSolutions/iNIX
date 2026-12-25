#!/bin/bash
# 9.INIX-585: CI cell of 3.INIX-553. Builds the WatchKit fixture (examples/xcodeproj-watch) on Linux once per Xcode lane, each with that Xcode's own SDKs read from
# its public Cirrus image, and compares the WatchApp bundles with the committed Xcode captures (examples/xcodeproj-watch/oracle553-xcode<lane>.log). No Mac.
#   ci553.sh WORK DOWNLOADS
# Lanes: 26 = LANES/xcode-26-cirrus (Xcode 26.0 17A324), 27 = LANES/xcode-27.0-cirrus (Xcode 27.0 27A266a); each holds sdks/ and meta/version.plist. LANES is
# $INIX_XCODE_LANES (scripts/ci/xcode-lanes-inputs.sh builds and restores both in CI), else DOWNLOADS. Tools: the patched swbuild (toolchains/swift-build-relocatable, INIX-658: its RUNPATH is $ORIGIN-relative, so no LD_LIBRARY_PATH), the viraptor actool,
# Swift 6.4.1, LLVM 23.1.3 (llvm-bitcode-strip), rcodesign 0.29.0, and bubblewrap for sandbox.sh when the host allows it: a CI pod does not, see sandbox.sh. Exit 1 when watch553.py compare finds an unexplained difference on either lane.
set -eu
W=$1 DL=$2; R=$(cd "$(dirname "$0")/../.." && pwd)
SW=$DL/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr; BASE=$HOME/.swiftpm/swift-sdks/darwin.artifactbundle
export SWBUILD=${INIX_SWBUILD:-$DL/../toolchains/swift-build-relocatable/swbuild} HOSTBIN=$SW/bin
export INIX_RCODESIGN=${INIX_RCODESIGN:-$(ls "$DL"/rcodesign-0.29.0/*/rcodesign "$DL"/rcodesign-0.29.0/rcodesign 2>/dev/null | head -n 1)}
export INIX_BITCODE_STRIP=$(ls "$DL"/llvm-23.1.3/*/bin/llvm-bitcode-strip | head -n 1)
export INIX_VIRAPTOR_ACTOOL=${INIX_VIRAPTOR_ACTOOL:-$DL/../toolchains/viraptor-actool/actool}
SWBUILD=$(realpath "$SWBUILD") INIX_VIRAPTOR_ACTOOL=$(realpath "$INIX_VIRAPTOR_ACTOOL") DL=$(realpath "$DL")
tools=(--ro "$(dirname "$SWBUILD")" --ro "$(dirname "$INIX_VIRAPTOR_ACTOOL")" --ro "$(dirname "$INIX_RCODESIGN")" --ro "$HOME/.swiftpm/swift-sdks")
LANES=$(realpath "${INIX_XCODE_LANES:-$DL}")
# the probe uses the overlay options sandbox.sh passes (bubblewrap 0.10 or later): a CI pod whose older bwrap starts but lacks them failed every build with
# "bwrap: Unknown option --overlay-src", so such a bwrap counts as unusable too
bwrap --unshare-all --die-with-parent --ro-bind / / --overlay-src /usr/libexec --tmp-overlay /usr/libexec true 2>/dev/null || { export INIX_SANDBOX_NONE=own-fixture; echo "ci553: bubblewrap cannot start here (or has no overlays); building our own fixture without it"; }
oracles=(); ro=()
for lane in 26 27; do
  case $lane in 26) X=$LANES/xcode-26-cirrus ;; 27) X=$LANES/xcode-27.0-cirrus ;; esac
  L=$W/lane$lane; rm -rf "$L/sdks077" "$L/sdks" "$L/dev"
  python3 -I "$R/scripts/swiftbuild/make_swift_sdk.py" --bundle "$BASE" --host-clang-resource-dir "$SW/lib/clang/21" --xcode-sdks "$X/sdks" --out "$L/sdks/darwin.artifactbundle" > /dev/null
  python3 -I "$R/scripts/swiftbuild/make_developer_dir.py" --bundle "$L/sdks/darwin.artifactbundle" --out "$L/dev" --standins --viraptor "$INIX_VIRAPTOR_ACTOOL" \
    --rcodesign "$INIX_RCODESIGN" --xcode-sdks "$X/sdks" --xcode-version-plist "$X/meta/version.plist" > /dev/null
  export DEV=$L/dev XCODE_VERSION_PLIST=$X/meta/version.plist
  (cd / && python3 -I "$R/scripts/xcodeproj-ingest/watch553.py" build --lane "$lane" --work "$W/linux" --sdks "$L/sdks" --ro "$X" --ro "$DL" --ro "$L" --ro "$R/scripts" "${tools[@]}")
  oracles+=(--oracle "$lane=$R/examples/xcodeproj-watch/oracle553-xcode$lane.log" --xcode-sdks "$lane=$X/sdks")
done
python3 -I "$R/scripts/xcodeproj-ingest/watch553.py" compare --linux "$W/linux" "${oracles[@]}" --out "$W/compare.json"
