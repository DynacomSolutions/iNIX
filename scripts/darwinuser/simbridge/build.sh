#!/bin/bash
# 14.INIX-809: build the simulator bridge stand-in. Usage: build.sh OUT
# Simulator binaries carry entitlements in __TEXT,__entitlements (XML) and __TEXT,__ents_der (DER).
# The DER section is generated deterministically at build time from the minimal clean-room entitlements.plist via scripts/swiftbuild/standins/derq.py.
set -euo pipefail
out=${1:?usage: build.sh OUT}
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../../.." && pwd)
der_tmp=$(mktemp "${out}.XXXXXX.der")
trap 'rm -f "$der_tmp"' EXIT
python3 -I "$repo/scripts/swiftbuild/standins/derq.py" query -f xml -i "$here/entitlements.plist" -o "$der_tmp" --raw
target=${INIX_SIM_TARGET:-arm64-apple-ios17.0-simulator}
sdk=${INIX_SIM_SDK:-${INIX_SDK_IPHONESIMULATOR:?}}
"${INIX_CLANG:?}" --target="$target" -isysroot "$sdk" -fuse-ld=lld -fobjc-arc \
  -framework Foundation -framework CoreServices \
  -Wl,-sectcreate,__TEXT,__entitlements,"$here/entitlements.plist" -Wl,-sectcreate,__TEXT,__ents_der,"$der_tmp" \
  -o "$out" "$here/simbridge.m"
