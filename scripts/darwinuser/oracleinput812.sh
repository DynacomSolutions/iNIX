#!/bin/bash
# 14.INIX-812 (R6, input), Mac oracle round 1. On an iPhone 17 Pro, iOS 27.0 simulator:
#   1. backboardd is restarted with the HID tap (fixtures/hidtap812.m: bootstrap look-ups, and every message to the Indigo and HID services or during an input window)
#      through `launchctl debug` on com.apple.backboardd only;
#   2. fixtures/touchprobe.m runs in the foreground (simctl launch --console-pty) and prints every touch and key press it gets and its button and field state;
#   3. the host tool fixtures/hidsend812.m sends taps (both variants of the last argument), a swipe and keys through SimulatorKit, printing each Indigo message as hex;
#   4. the tap logs, the probe's lines, the host tool's lines and a screenshot (base64) are printed.
# Read only on Apple's software: only Apple's command-line tools run and nothing is disassembled. Start it only with scratch/r3/oracle-dispatch.sh style dispatch (runner xcode27).
set +e
cd "$(dirname "$0")/../.." || exit 1
W=$(mktemp -d)
step() { local n=$1; shift; perl -e 'alarm shift; exec @ARGV' 600 "$@" >"$W/o" 2>"$W/e"; local rc=$?
  echo "--- $n"; cat "$W/o"; echo "--- $n stderr"; tail -20 "$W/e"; echo "--- $n exit $rc"; }
echo "=== INIX-812IN HOST"; sw_vers; xcodebuild -version | head -1
DEV=$(xcode-select -p); echo "developer dir $DEV"
SDK=$(xcrun --sdk iphonesimulator --show-sdk-path)
XC=$(cd "$DEV/../.." && pwd); echo "xcode app $XC"
SK=$(find "$XC" -path "*SimulatorKit.framework/SimulatorKit" -not -path "*Versions/*" 2>/dev/null | head -1)
[ -n "$SK" ] || SK=$(find "$XC" -path "*SimulatorKit.framework/Versions/A/SimulatorKit" 2>/dev/null | head -1)
echo "=== INIX-812IN SIMULATORKIT ${SK:-none}"; export SIMKIT="$SK"
nm -gU "$SK" 2>&1 | grep -iE "indigo|HIDMessage|HIDClient" | head -80
echo "=== INIX-812IN SIMULATORKIT STRINGS"; strings - "$SK" 2>/dev/null | grep -iE "indigo|legacyhid|HIDClient|sendWithMessage|IndigoHID" | sort -u | head -80
SH=$(find /Library/Developer/PrivateFrameworks/CoreSimulator.framework "$XC" /Library/Developer/CoreSimulator -path "*iphoneos*" -name SimulatorHID 2>/dev/null | head -1)
[ -n "$SH" ] || SH=$(find /Library/Developer/PrivateFrameworks/CoreSimulator.framework /Library/Developer/CoreSimulator -name SimulatorHID -type f 2>/dev/null | head -1)
echo "=== INIX-812IN SIMULATORHID ${SH:-none}"
if [ -n "$SH" ]; then otool -L "$SH" | head -30; echo "--- nm"; nm -gU "$SH" 2>&1 | head -80; echo "--- objc"; otool -ov "$SH" 2>&1 | grep -E "name 0x|Class|imp " | head -200; echo "--- strings"; strings - "$SH" | grep -iE "indigo|registration|hid|port|mach|upstream|bootstrap|service" | sort -u | head -200; fi
step hidtap xcrun clang --target=arm64-apple-ios17.0-simulator -isysroot "$SDK" -dynamiclib -O1 -fobjc-arc -framework Foundation -framework CoreGraphics -lobjc \
  -o "$W/hidtap.dylib" scripts/darwinuser/fixtures/hidtap812.m
step hidtapsign codesign -s - -f "$W/hidtap.dylib"
step hidsend xcrun clang -O1 -fobjc-arc -framework Foundation -framework CoreGraphics -o "$W/hidsend" scripts/darwinuser/fixtures/hidsend812.m
mkdir -p "$W/TouchProbe.app"; cp scripts/darwinuser/fixtures/touchprobe-Info.plist "$W/TouchProbe.app/Info.plist"
step build xcrun clang --target=arm64-apple-ios16.0-simulator -isysroot "$SDK" -fobjc-arc -framework UIKit -framework Foundation -framework CoreGraphics \
  -o "$W/TouchProbe.app/TouchProbe" scripts/darwinuser/fixtures/touchprobe.m
step sign codesign -s - -f "$W/TouchProbe.app"
RT=$(xcrun simctl list runtimes | grep -o 'com.apple.CoreSimulator.SimRuntime.iOS-27-0' | head -1); echo "runtime $RT"
U=$(xcrun simctl create inix-812in com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro "$RT"); echo "=== INIX-812IN DEVICE $U"
xcrun simctl bootstatus "$U" -b >/dev/null 2>&1
TAPDIR="$W/tap"; mkdir -p "$TAPDIR"; chmod 777 "$TAPDIR"; export INIX_TAP_DIR="$TAPDIR"
step list0 xcrun simctl spawn "$U" launchctl list
cp "$W/o" "$W/list0"
P=$(awk '$3 == "com.apple.backboardd" && $1 ~ /^[0-9]+$/ {print $1; exit}' "$W/list0"); echo "=== INIX-812IN backboardd PID ${P:-none}"
ok=
for D in user/501 system gui/501; do
  perl -e 'alarm shift; exec @ARGV' 60 xcrun simctl spawn "$U" launchctl debug "$D/com.apple.backboardd" --environment DYLD_INSERT_LIBRARIES="$W/hidtap.dylib" INIX_TAP_DIR="$TAPDIR" >"$W/d" 2>&1
  rc=$?; echo "--- debug $D exit $rc"; head -5 "$W/d"
  if [ $rc -eq 0 ]; then ok=$D; break; fi
done
echo "=== INIX-812IN DEBUG domain ${ok:-none}"
[ -n "$ok" ] && [ -n "$P" ] && kill "$P"
sleep 25
step list1 xcrun simctl spawn "$U" launchctl list
step bootstatus xcrun simctl bootstatus "$U" -b
step install xcrun simctl install "$U" "$W/TouchProbe.app"
perl -e 'alarm 400; exec @ARGV' xcrun simctl launch --console-pty "$U" uk.co.dynacom.inix.touchprobe > "$W/tp.txt" 2>&1 &
L=$!
for i in $(seq 1 60); do grep -q "touchprobe: scene connected" "$W/tp.txt" 2>/dev/null && break; sleep 1; done
sleep 4
echo "=== INIX-812IN PROBE BEFORE"; cat "$W/tp.txt"
hs() { local n=$1; shift; echo "=== INIX-812IN HIDSEND $n"; perl -e 'alarm 120; exec @ARGV' "$W/hidsend" "$U" "$DEV" "$@"; echo "=== INIX-812IN HIDSEND $n exit $?"; }
M0=$(wc -l < "$W/tp.txt")
hs tap-v0 window on tap 201 330 0 sleep 2 tap 50 100 0 sleep 1 tap 350 800 0 sleep 1 window off
echo "=== INIX-812IN PROBE tap-v0"; tail -n +$((M0 + 1)) "$W/tp.txt"; M0=$(wc -l < "$W/tp.txt")
hs tap-v1 window on tap 201 330 1 sleep 2 window off
echo "=== INIX-812IN PROBE tap-v1"; tail -n +$((M0 + 1)) "$W/tp.txt"; M0=$(wc -l < "$W/tp.txt")
hs tap-field window on tap 201 420 0 sleep 2 tap 201 420 1 sleep 2 window off
echo "=== INIX-812IN PROBE tap-field"; tail -n +$((M0 + 1)) "$W/tp.txt"; M0=$(wc -l < "$W/tp.txt")
hs keys window on key 4 sleep 1 key 5 sleep 1 window off
echo "=== INIX-812IN PROBE keys"; tail -n +$((M0 + 1)) "$W/tp.txt"; M0=$(wc -l < "$W/tp.txt")
hs swipe window on swipe 100 600 300 600 8 0 sleep 2 swipe 100 600 300 600 8 1 sleep 2 window off
echo "=== INIX-812IN PROBE swipe"; tail -n +$((M0 + 1)) "$W/tp.txt"
step screenshot xcrun simctl io "$U" screenshot "$W/sim.png"
for f in "$TAPDIR"/*.log; do [ -f "$f" ] || continue; echo "=== INIX-812IN TAP $(basename "$f") $(wc -l < "$f") lines"; head -9000 "$f" | cut -c1-3000; done
echo "--- sim.png base64"; base64 -b 76 < "$W/sim.png"; echo "--- end base64"
kill $L 2>/dev/null; xcrun simctl terminate "$U" uk.co.dynacom.inix.touchprobe >/dev/null 2>&1
xcrun simctl shutdown "$U" >/dev/null 2>&1; xcrun simctl delete "$U"
rm -rf "$W"; echo "=== INIX-812IN END"; exit 0
