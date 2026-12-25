#!/bin/bash
# usage: negative.sh [DIR for logs]. Type-checks each negatives/*.swift for arm64 iOS against the Xcode 27 SDK with the
# Linux plugin loaded (line 2 "// MODULES: a,b" narrows the modules the plugin serves, for controls); passes when the compile fails and the output holds the text after "// EXPECT:".
set -u
D=${INIX_DATA:-$HOME/.inix}; W=${MACROS_SCRATCH:-$D/scratch/inix-085}
R=$(cd "$(dirname "$0")/../.." && pwd)
export PATH=$D/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin:$PATH
B=${SWIFT_SDK_BUNDLE:-$HOME/.swiftpm/swift-sdks/darwin.artifactbundle}  # read only
SDK=$B/Developer/Platforms/iPhoneOS.platform/Developer/SDKs/iPhoneOS27.0.sdk
RES=$B/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/swift
P=$W/plugin-build/release/AppleMacrosPlugin
mkdir -p "$W/logs"; fail=0
for f in "$R"/scripts/apple-macros/negatives/*.swift; do
  n=$(basename "$f" .swift); want=$(sed -n '1s#^// EXPECT: ##p' "$f")
  mods=$(sed -n '2s#^// MODULES: ##p' "$f"); mods=${mods:-SwiftDataMacros,TipKitMacros,AppIntentsMacros,FoundationMacros}
  CMD=(swiftc -typecheck -target arm64-apple-ios26.0 -sdk "$SDK" -resource-dir "$RES" -Xfrontend -enable-cross-import-overlays
       -load-plugin-executable "$P#$mods" "$f")
  echo "${CMD[*]}" > "$W/logs/neg-$n.cmd"
  systemd-run --user --scope -q -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M timeout 300 nice -n19 "${CMD[@]}" > "$W/logs/neg-$n.log" 2>&1
  rc=$?
  if [ $rc -ne 0 ] && grep "error:" "$W/logs/neg-$n.log" | grep -qF -- "$want"; then echo "neg-$n rc=$rc PASS"; else echo "neg-$n rc=$rc FAIL (wanted: $want)"; fail=1; fi
done
exit $fail
