#!/bin/bash
# 10.INIX-699: Mac oracle for the tvOS UIKit app launch (TVLab) that scripts/darwinuser/tvos673.sh runs on Linux: create an Apple TV 4K
# (3rd generation) on the tvOS 27.0 runtime, boot, install TVLab, launch, the process still running 5 s later, terminate, the process
# gone, delete. The steps have the names and layout of tvos673.sh, so tvos673_eq.py reads both.
# Workflow xctest-oracle.yml (runner xcode27), script scripts/darwinuser/oracle699.sh. Output is between "=== INIX-699" markers.
# Only Apple's command-line tools are run; nothing is disassembled.
set +e
cd "$(dirname "$0")/../.." || exit 1
W=$(mktemp -d)
step() { # step NAME CMD...: stdout, stderr and the exit code of one command, kept apart
  local n=$1; shift
  perl -e 'alarm shift; exec @ARGV' 600 "$@" >"$W/o" 2>"$W/e"; local rc=$?  # the Mac has no timeout(1); bounded by a perl alarm, as wv674.sh
  echo "--- $n"; cat "$W/o"; echo "--- $n stderr"; cat "$W/e"; echo "--- $n exit $rc"
}
echo "=== INIX-699 HOST"; sw_vers; xcodebuild -version | head -1
RT=$(xcrun simctl list runtimes | grep -o 'com.apple.CoreSimulator.SimRuntime.tvOS-27-0' | head -1)
echo "runtime $RT"
U=$(xcrun simctl create inix-699 com.apple.CoreSimulator.SimDeviceType.Apple-TV-4K-3rd-generation-4K "$RT")
echo "udid $U"
xcrun simctl bootstatus "$U" -b >/dev/null 2>&1
mkdir -p "$W/tvlab"; unzip -q examples/install-artefacts/TVLab-appletvsimulator.ipa -d "$W/tvlab"
echo "=== INIX-699 LAUNCH"
step install-tvlab xcrun simctl install "$U" "$(ls -d "$W"/tvlab/Payload/*.app)"
step launch-tvlab xcrun simctl launch "$U" uk.co.dynacom.inix.tvoslab
PID=$(sed -n 's/^uk.co.dynacom.inix.tvoslab: \([0-9][0-9]*\)$/\1/p' "$W/o" 2>/dev/null)
sleep 5
step alive-tvlab ps -p "${PID:-0}" -o pid=
step terminate-tvlab xcrun simctl terminate "$U" uk.co.dynacom.inix.tvoslab
sleep 2
step gone-tvlab ps -p "${PID:-0}" -o pid=
echo "=== INIX-699 CLEANUP"
xcrun simctl shutdown "$U" >/dev/null 2>&1; xcrun simctl delete "$U"
rm -rf "$W"
echo "=== INIX-699 END"
exit 0
