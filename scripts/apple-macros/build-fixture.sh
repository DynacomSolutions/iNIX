#!/bin/bash
# usage: build-fixture.sh NAME SDK CONFIG [extra swift build args...]
# Builds the Linux plugin (scripts/apple-macros) once, then examples/apple-macros for an Apple SDK
# with the plugin loaded through -load-plugin-executable. Logs go to $W/logs/NAME.{cmd,log}.
set -u
D=${INIX_DATA:-$HOME/.inix}; W=${MACROS_SCRATCH:-$D/scratch/inix-085}
R=$(cd "$(dirname "$0")/../.." && pwd)
export PATH=$D/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin:$PATH
N=$1; S=$2; C=$3; shift 3
LIM=(systemd-run --user --scope -q -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M timeout 1500 nice -n19)
mkdir -p "$W/logs"
if [ ! -x "$W/plugin-build/release/AppleMacrosPlugin" ]; then
  (cd "$R/scripts/apple-macros" && "${LIM[@]}" swift build --scratch-path "$W/plugin-build" -c release) || exit 1
fi
P=$W/plugin-build/release/AppleMacrosPlugin
cd "$R/examples/apple-macros"
CMD=(swift build --swift-sdk "$S" --build-system native --scratch-path "$W/b-$N" -c "$C" -v
     -Xswiftc -load-plugin-executable -Xswiftc "$P#SwiftDataMacros,TipKitMacros,AppIntentsMacros,FoundationMacros" "$@")
echo "${CMD[*]}" > "$W/logs/$N.cmd"
"${LIM[@]}" "${CMD[@]}" > "$W/logs/$N.log" 2>&1
echo "$N rc=$?"
