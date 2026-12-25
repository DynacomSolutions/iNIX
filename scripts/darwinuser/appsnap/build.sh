#!/bin/sh
# 14.INIX-921: build the in-app window snapshot library (appsnap.m) for the iOS simulator.
#   sh scripts/darwinuser/appsnap/build.sh OUT.dylib   (needs INIX_CLANG and INIX_SDK_IPHONESIMULATOR, as the consumer env.sh sets)
set -eu
here=$(cd "$(dirname "$0")" && pwd); out=$1
"$INIX_CLANG" --target=arm64-apple-ios17.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" -fuse-ld=lld -dynamiclib -fobjc-arc -O1 \
  -framework Foundation -framework UIKit -framework QuartzCore -framework CoreGraphics -framework ImageIO -framework UniformTypeIdentifiers \
  -install_name @rpath/libinix_appsnap.dylib -o "$out" "$here/appsnap.m"
