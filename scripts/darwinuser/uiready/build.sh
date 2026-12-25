#!/bin/bash
# mo-4zvmmv: build uiready.dylib and gazed for the visionOS simulator, or with --selftest the program that tests uiready.m without XCTest and without a device.
#   build.sh OUT_DIR | build.sh --selftest OUT      (needs INIX_CLANG, INIX_SIM_TARGET and INIX_SIM_SDK, as simdevice.sh sets them)
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
cc() { "${INIX_CLANG:?}" --target="${INIX_SIM_TARGET:?}" -isysroot "${INIX_SIM_SDK:?}" -fuse-ld=lld -fobjc-arc -O1 -Wall -framework Foundation "$@"; }
if [ "${1:-}" = --selftest ]; then cc -o "${2:?usage: build.sh --selftest OUT}" "$here/selftest.m"; exit; fi
out=${1:?usage: build.sh OUT_DIR}
mkdir -p "$out"
cc -dynamiclib -install_name @rpath/uiready.dylib -o "$out/uiready.dylib" "$here/uiready.m"
# a simulator program has its entitlements in two sections (XML and DER), as in simbridge/build.sh
der=$(mktemp "$out/der.XXXXXX"); trap 'rm -f "$der"' EXIT
python3 -I "$here/../../swiftbuild/standins/derq.py" query -f xml -i "$here/entitlements.plist" -o "$der" --raw
cc -Wl,-sectcreate,__TEXT,__entitlements,"$here/entitlements.plist" -Wl,-sectcreate,__TEXT,__ents_der,"$der" -o "$out/gazed" "$here/gazed.m"
