#!/bin/sh
# 10.INIX-692, 14.INIX-817: build softmtl.dylib (arm64 macOS or iOS simulator) with the host clang and lld against a Darwin SDK.
#   sh scripts/darwinuser/softmtl/build.sh SDK [OUT]       macOS: SDK is a MacOSX.sdk directory; default OUT: softmtl.dylib next to this script
#   sh scripts/darwinuser/softmtl/build.sh --sim [OUT]     iOS simulator: uses INIX_CLANG (or CC), INIX_SIM_SDK/INIX_SDK_IPHONESIMULATOR, INIX_SIM_TARGET
# Compiler commands can include whitespace-separated launcher arguments.
# On a Mac: CC="xcrun clang" SOFTMTL_LD=" " (the system linker).
# Use: DYLD_INSERT_LIBRARIES=OUT for a program run under dxrun (scripts/darwinuser/run.sh or sim-launch via INIX_SOFTMTL).
set -eu
here=$(cd "$(dirname "$0")" && pwd)
sim=0
if [ "${1:-}" = "--sim" ]; then
    sim=1
    shift
    sdk=${INIX_SIM_SDK:-${INIX_SDK_IPHONESIMULATOR:?}}
    out=${1:-$here/libinix_softmtl.dylib}
    target=${INIX_SIM_TARGET:-${SOFTMTL_TARGET:-arm64-apple-ios17.0-simulator}}
    cc=${INIX_CLANG:-${CC:-clang}}
    iname=@rpath/libinix_softmtl.dylib
else
    sdk=$1; out=${2:-$here/softmtl.dylib}
    target=${SOFTMTL_TARGET:-arm64-apple-macos14.0}
    cc=${CC:-clang}
    iname=$out
    case "$target" in *-simulator) sim=1; iname=@rpath/libinix_softmtl.dylib ;; esac
fi
if [ -x "$cc" ]; then
    set -- "$cc"
else
    set -f
    # Split the compiler command without expanding filename patterns.
    set -- $cc
    set +f
fi
if [ "$sim" -eq 1 ]; then
    # mo-4zvmmv: the watchOS SDK has no Metal, IOSurface or IOKit framework
    fw=$(mktemp -d); trap 'rm -rf "$fw"' EXIT
    sh "$here/../fixtures/simfw.sh" "$sdk" "$target" "$fw" Metal IOSurface IOKit > /dev/null
    "$@" --target="$target" -isysroot "$sdk" -F "$fw" -D__WATCHOS_PROHIBITED= -D__WATCHOS_UNAVAILABLE= -fobjc-arc -O2 -g0 -Wall -Wno-protocol -Wno-objc-protocol-property-synthesis \
        -Wno-incomplete-implementation -Wno-unused-function -Wno-deprecated-declarations -Wno-unguarded-availability-new -Wno-objc-property-implementation \
        -dynamiclib ${SOFTMTL_LD:--fuse-ld=lld} -install_name "$iname" -framework Foundation -framework Metal -framework IOSurface -lobjc \
        -o "$out" "$here/softmtl.m" "$here/oslog.c" "$here/bridge.c"
else
    "$@" --target="$target" -isysroot "$sdk" -fobjc-arc -O2 -g0 -Wall -Wno-protocol -Wno-objc-protocol-property-synthesis \
        -Wno-incomplete-implementation -Wno-unused-function -Wno-deprecated-declarations -Wno-unguarded-availability-new -Wno-objc-property-implementation \
        -dynamiclib ${SOFTMTL_LD:--fuse-ld=lld} -install_name "$iname" -framework Foundation -framework Metal -framework CoreVideo -framework IOSurface -lobjc \
        -o "$out" "$here/softmtl.m" "$here/softlink.m" "$here/oslog.c" "$here/bridge.c"
fi
echo "$out"
