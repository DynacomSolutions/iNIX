#!/bin/sh
# mo-v3vqcw: the Swift Build tools of the public image (Dockerfile.inix), built from the pinned public sources. No registry is used.
#   build-swift-tools.sh swbuild WORK OUT               swbuild and SWBBuildServiceBundle (swiftbuild/build_swbuild.sh), with their resource folders
#   build-swift-tools.sh driver WORK OUT                the SwiftPM driver swift-build (swiftbuild/build_driver.sh), with its resource folder
#   build-swift-tools.sh join SWBUILD_OUT DRIVER_OUT SWIFT_LIB DEST
#       one relocatable folder (swiftbuild/relocate_runpath.py): the three binaries, the Swift runtime libraries that they load, the resources
# The patch lists are those of ci/swbuild-inputs.sh and ci/swiftpm-driver-inputs.sh, so the image and the consumer entry have the same patches.
# SWIFT_JOBS: compile jobs. The two build scripts ask for 8, and their text is part of the CI cache keys, so a front of `swift` changes the number.
# SWIFT_BIN: the bin folder of the Swift 6.4.1 toolchain. SWIFT_FLAGS: more `swift build` flags (a host without the SQLite and ncurses headers).
set -eu
export SWIFT_BIN="${SWIFT_BIN:-/opt/inix/swift/usr/bin}"
HERE=$(cd "$(dirname "$0")" && pwd); S=$(dirname "$HERE")
. "$S/ci/linux-host.sh"
patches() {  # FILE: its PATCHES="..." line
  p=$(sed -n 's/^PATCHES="\([0-9 ]*\)"$/\1/p' "$S/ci/$1"); [ -n "$p" ] || { echo "build-swift-tools: no PATCHES line in $1" >&2; exit 1; }; echo "$p"
}
logs() { for f in "$1"/*.log; do echo "== $f"; tail -n 40 "$f"; done >&2; exit 1; }
licences() {  # CHECKOUTS OUT: the licence and notice files of the packages that are linked into the tools
  for d in "$1"/*/; do for f in "$d"LICENSE* "$d"NOTICE*; do [ ! -f "$f" ] || { mkdir -p "$2/$(basename "$d")"; cp "$f" "$2/$(basename "$d")/"; }; done; done
}
jobs_front() {  # WORK: put the front of `swift` in WORK/front and point SWIFT_BIN at it
  [ -n "${SWIFT_JOBS:-}" ] || return 0
  mkdir -p "$1/front"
  cat > "$1/front/swift" <<EOF
#!/bin/bash
a=(); p=
for x; do if [ "\$p" = -j ]; then a+=("$SWIFT_JOBS"); else a+=("\$x"); fi; p=\$x; done
exec "$SWIFT_BIN/swift" "\${a[@]}"
EOF
  chmod +x "$1/front/swift"; SWIFT_BIN=$1/front
}

case "${1:-}" in
swbuild)
  W=$2; O=$3; jobs_front "$W"; P=$(patches swbuild-inputs.sh)
  BUILDS=1 NO_NS=1 SWB_PATCHES="$P" SWB_SWIFT_FLAGS="${SWIFT_FLAGS:-}" bash "$S/swiftbuild/build_swbuild.sh" "$W" "$O" || logs "$W"
  R=$W/b1/swift-build/.build/$linux_arch-unknown-linux-gnu/release
  mv "$O/swbuild-1" "$O/swbuild"; mv "$O/SWBBuildServiceBundle-1" "$O/SWBBuildServiceBundle"; cp -R "$R"/SwiftBuild_*.resources "$O/"
  licences "$W/b1/swift-build/.build/checkouts" "$O/licenses"; mkdir -p "$O/licenses/swift-build"; cp "$W/b1/swift-build/LICENSE.txt" "$O/licenses/swift-build/" ;;
driver)
  W=$2; O=$3; jobs_front "$W"; P=$(patches swiftpm-driver-inputs.sh)
  BUILDS=1 NO_NS=1 DRIVER_PATCHES="$P" DRIVER_SWIFT_FLAGS="${SWIFT_FLAGS:-}" bash "$S/swiftbuild/build_driver.sh" "$W" "$O" || logs "$W"
  R=$W/b1/swift-package-manager/.build/$linux_arch-unknown-linux-gnu/release
  mv "$O/swift-build-1" "$O/swift-build"; cp -R "$R"/SwiftPM_*.resources "$O/"
  licences "$W/b1/swift-package-manager/.build/checkouts" "$O/licenses"; mkdir -p "$O/licenses/swift-package-manager"; cp "$W/b1/swift-package-manager/LICENSE.txt" "$O/licenses/swift-package-manager/" ;;
join)
  B=$2; V=$3; L=$4; D=$5; M=$D.src
  rm -rf "$M"; mkdir -p "$M"; cp -R "$B"/swbuild "$B"/SWBBuildServiceBundle "$B"/SwiftBuild_*.resources "$V"/swift-build "$V"/SwiftPM_*.resources "$M/"
  python3 -I "$S/swiftbuild/relocate_runpath.py" make --src "$M" --swift-lib "$L" --out "$D"
  rm -rf "$M"
  python3 -I "$S/swiftbuild/relocate_runpath.py" check "$D"
  "$D/swbuild" --help > /dev/null; "$D/swift-build" --version
  "$D/SWBBuildServiceBundle" --help < /dev/null 2>&1 | grep -q "Swift Build Build Service" ;;
*) sed -n 2,10p "$0"; exit 2 ;;
esac
