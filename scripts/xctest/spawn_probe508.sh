#!/bin/bash
# 10.INIX-508: why does the universal MacLab, signed on Linux with rcodesign, not spawn on macOS (launchd job spawn failed, exit 137) while the codesign --force --deep copy runs?
# Unpacks the rcodesign-signed MacLab.app from examples/xctest-runner/inputs-macos.tar.gz and starts copies re-signed in different ways, printing the signature of each and the
# AMFI, amfid, launchd and kernel log lines of each start. Runs only on the macOS VM (workflow runtime-sim.yml, input sign508). Results between markers; always exits 0.
set +e
cd "$(dirname "$0")/../.." || exit 1
W="${RUNNER_TEMP:-/tmp}/inix508"; rm -rf "$W"; mkdir -p "$W/src"
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }   # to SECONDS CMD...
tar -C "$W/src" -xzf examples/xctest-runner/inputs-macos.tar.gz MacLab.app
echo "=== INIX-508 HOST"; sw_vers; csrutil status 2>&1; nvram boot-args 2>&1 | head -2; sysctl kern.bootargs 2>&1 | head -2
sig() { echo "--- $1"; codesign -dvvv "$2" 2>&1 | grep -E "Identifier|Format|CodeDirectory|Signature|flags|Hash type|Runtime|TeamIdentifier|Info.plist|Sealed|Authority"; echo "entitlements:"; codesign -d --entitlements :- "$2" 2>&1 | grep -v "^Executable"; echo "requirements:"; codesign -d -r- "$2" 2>&1 | grep -v "^Executable" | head -5; echo "verify:"; codesign --verify --deep --strict --verbose=2 "$2" 2>&1 | tail -3; }
try() {  # name app
  local n=$1 a=$2 e=$a/Contents/MacOS/MacLab
  echo "=== INIX-508 TRY $n"
  sig "$n main binary" "$a/Contents/MacOS/MacLab"; sig "$n helper" "$a/Contents/Helpers/lab-helper"
  local t0; t0=$(date "+%Y-%m-%d %H:%M:%S")
  to 8 "$e" >/dev/null 2>"$W/$n.err"; echo "direct exec exit $? $(head -c 300 "$W/$n.err")"
  to 12 open -n -a "$a" >/dev/null 2>"$W/$n.open.err"; echo "open exit $? $(head -c 300 "$W/$n.open.err")"; sleep 3; echo "running: $(pgrep -f "$a/Contents/MacOS/MacLab" | head -1)"; pkill -f "$a/Contents/MacOS/MacLab"
  sleep 2
  echo "--- unified log since $t0"
  to 90 log show --start "$t0" --style compact --predicate 'process == "amfid" OR process == "kernel" OR sender == "AppleMobileFileIntegrity" OR (process == "launchd" AND eventMessage CONTAINS[c] "MacLab") OR (process == "runningboardd" AND eventMessage CONTAINS[c] "MacLab") OR (process == "taskgated" AND eventMessage CONTAINS[c] "MacLab")' 2>&1 | grep -i -E "maclab|amfi|restrict|entitle|sandbox|code ?sign|killed|spawn|disallow|validat" | head -40 | cut -c1-400
  ls ~/Library/Logs/DiagnosticReports 2>/dev/null | grep -i maclab | tail -3
}
cp -R "$W/src/MacLab.app" "$W/A.app";  try A-rcodesign-as-shipped "$W/A.app"
cp -R "$W/src/MacLab.app" "$W/B.app";  codesign --force --deep --sign - --timestamp=none "$W/B.app" 2>&1 | tail -1; try B-codesign-force-deep "$W/B.app"
cp -R "$W/src/MacLab.app" "$W/C.app";  codesign --force --deep --sign - --timestamp=none --preserve-metadata=entitlements "$W/C.app" 2>&1 | tail -1; try C-codesign-keep-entitlements "$W/C.app"
cp -R "$W/src/MacLab.app" "$W/D.app";  codesign --force --deep --sign - --timestamp=none -o runtime "$W/D.app" 2>&1 | tail -1; try D-codesign-runtime-no-entitlements "$W/D.app"
cp -R "$W/src/MacLab.app" "$W/E.app";  codesign --force --deep --sign - --timestamp=none --preserve-metadata=entitlements -o runtime "$W/E.app" 2>&1 | tail -1; try E-codesign-keep-entitlements-and-runtime "$W/E.app"
# F: the shipped inputs-macos.tar.gz MacLab (after the 10.INIX-508 fix: restricted entitlements dropped before the rcodesign sign) must spawn as it is
echo "=== INIX-508 FIXED"; mkdir -p "$W/fixed"; tar -C "$W/fixed" -xzf examples/xctest-runner/inputs-macos.tar.gz MacLab.app; cp -R "$W/fixed/MacLab.app" "$W/F.app"; try F-rcodesign-fixed "$W/F.app"
echo "=== INIX-508 END"
