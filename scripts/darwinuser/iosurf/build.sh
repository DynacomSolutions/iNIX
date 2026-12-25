#!/bin/sh
# Build the iNIX IOSurface stand-in for the iOS simulator or macOS under dxrun.
#   sh scripts/darwinuser/iosurf/build.sh OUT.dylib   (needs INIX_CLANG and INIX_SDK_IPHONESIMULATOR, as the consumer env.sh sets)
#   sh scripts/darwinuser/iosurf/build.sh --mac OUT.dylib   (needs INIX_CLANG and INIX_SDK_MACOSX)
set -eu
here=$(cd "$(dirname "$0")" && pwd)
if [ "${1:-}" = --mac ]; then
    shift
    target=${INIX_MAC_TARGET:-arm64-apple-macos14.0}
    sdk=${INIX_SDK_MACOSX:?}
else
    target=${INIX_SIM_TARGET:-arm64-apple-ios17.0-simulator}
    sdk=${INIX_SIM_SDK:-${INIX_SDK_IPHONESIMULATOR:?}}
fi
out=$1
t=$(mktemp -d)
trap 'rm -rf "$t"' EXIT
# mo-4zvmmv: the watchOS SDK has no IOSurface or IOKit framework (fixtures/simfw.sh makes them; nothing is made for the other platforms)
mkdir "$t/F"; tbd=$(sh "$here/../fixtures/simfw.sh" "$sdk" "$target" "$t/F" IOSurface IOKit | head -1)
python3 -I "$here/gen.py" "$tbd" "$here/iosurf.m" "$t/fwd.S"
"$INIX_CLANG" --target="$target" -isysroot "$sdk" -F "$t/F" -D__WATCHOS_PROHIBITED= -D__WATCHOS_UNAVAILABLE= -fuse-ld=lld -dynamiclib -fobjc-arc -O2 \
  -framework Foundation -framework IOSurface -install_name @rpath/libinix_iosurface.dylib -o "$out" "$t/fwd.S" "$here/iosurf.m"
