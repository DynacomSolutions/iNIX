#!/bin/sh
# 14.INIX-807: build the iNIX SimFramebuffer stand-in for the iOS simulator. names.txt: the plug-in's exported function names (llvm-nm of Apple's
# SimFramebuffer.framework); the ones simfb.m defines are left out of the generated trampolines.
#   sh scripts/darwinuser/simfb/build.sh OUT   (needs INIX_CLANG and INIX_SDK_IPHONESIMULATOR, as the consumer env.sh sets)
set -eu
here=$(cd "$(dirname "$0")" && pwd); out=$1; t=$(mktemp -d)
grep -hE '^[^ /#].*[)] *[{]' "$here/simfb.m" "$here/swap_capture.h" | grep -oE ' [*]?(SFB|simFramebuffer)[A-Za-z0-9]*[(]' | tr -d ' *(' | sort -u > "$t/impl"
grep -vxF -f "$t/impl" "$here/names.txt" > "$t/stub"
python3 -I "$here/gen.py" "$t/stub" "$t/stubs.S"
target=${INIX_SIM_TARGET:-arm64-apple-ios17.0-simulator}
sdk=${INIX_SIM_SDK:-${INIX_SDK_IPHONESIMULATOR:?}}
mkdir "$t/F"; sh "$here/../fixtures/simfw.sh" "$sdk" "$target" "$t/F" IOSurface > /dev/null   # mo-4zvmmv: the watchOS SDK has no IOSurface framework
"$INIX_CLANG" --target="$target" -isysroot "$sdk" -F "$t/F" -fuse-ld=lld -dynamiclib -fobjc-arc -O2 \
  -framework Foundation -framework CoreFoundation -framework IOSurface -install_name /System/Library/PrivateFrameworks/SimFramebuffer.framework/SimFramebuffer \
  -o "$out" "$t/stubs.S" "$here/simfb.m" "$here/data.c"
rm -rf "$t"
