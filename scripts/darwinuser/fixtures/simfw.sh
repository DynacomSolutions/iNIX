#!/bin/sh
# mo-4zvmmv: frameworks that a simulator SDK leaves out although its runtime has them, for the builds of the device stand-ins.
#   sh scripts/darwinuser/fixtures/simfw.sh SDK TARGET OUTDIR FRAMEWORK...
# The watchOS SDK ships no IOKit, IOSurface or Metal framework, but the watchOS simulator runtime has all three under the install names of iOS. For each
# FRAMEWORK that SDK does not have, this makes OUTDIR/FRAMEWORK.framework from the iOS simulator SDK of the same Xcode (INIX_SDK_IPHONESIMULATOR): links to its
# headers and modules, and its export list with the platform of TARGET (arm64-apple-watchos10.0-simulator gives arm64-watchos-simulator). It prints the path of
# each framework's .tbd, one a line, in the order asked. Callers pass `-F OUTDIR`: an OUTDIR that stays empty changes nothing for the other platforms.
set -eu
sdk=$1 target=$2 out=$3; shift 3
plat=$(printf '%s\n' "$target" | sed -E 's/^[^-]+-apple-([a-z]+)[0-9.]*(-simulator)?$/\1\2/')
case "$plat" in ios-simulator) for n in "$@"; do echo "$sdk/System/Library/Frameworks/$n.framework/$n.tbd"; done; exit 0 ;; esac   # the source of the others: nothing to make
for n in "$@"; do
  own=$sdk/System/Library/Frameworks/$n.framework/$n.tbd
  [ ! -f "$own" ] || { echo "$own"; continue; }
  ios=${INIX_SDK_IPHONESIMULATOR:?$sdk has no $n.framework, so INIX_SDK_IPHONESIMULATOR is needed}/System/Library/Frameworks/$n.framework
  fw=$out/$n.framework; mkdir -p "$fw"
  for l in Headers Modules; do [ ! -d "$ios/$l" ] || ln -sfn "$ios/$l" "$fw/$l"; done
  sed -E "s/(arm64e?|x86_64)-ios-simulator/\1-$plat/g" "$ios/$n.tbd" > "$fw/$n.tbd"
  grep -q -- "arm64-$plat" "$fw/$n.tbd" || { echo "simfw: $ios/$n.tbd has no arm64-ios-simulator target" >&2; exit 1; }
  echo "$fw/$n.tbd"
done
