#!/bin/bash
# 14.INIX-937 (R6, input), Mac oracle round 3: the register layout of the scroll function and more button codes (round 2 found the messages: see docs/research/inix-937-input.md); the home button, a two-finger touch and scroll candidates (round 1: oracleinput812.sh). On an iPhone 17 Pro, iOS 27.0 simulator:
#   1. backboardd is restarted with the HID tap (fixtures/hidtap812.m: bootstrap look-ups, and every message to the Indigo and HID services or during an input window)
#      through `launchctl debug` on com.apple.backboardd only;
#   2. fixtures/touchprobe.m runs in the foreground (simctl launch --console-pty) and prints every touch and key press it gets and its button and field state;
#   3. the host tool fixtures/hidsend937.m sends IndigoHIDMessageForButton (home), a two-finger touch and scroll candidates through SimulatorKit, printing each Indigo message as hex;
#   4. the tap logs, the probe's lines, the host tool's lines and a screenshot (base64) are printed.
# Read only on Apple's software: only Apple's command-line tools run and nothing is disassembled. Start it only with scratch/r3/oracle-dispatch.sh style dispatch (runner xcode27).
set +e
cd "$(dirname "$0")/../.." || exit 1
W=$(mktemp -d)
step() { local n=$1; shift; perl -e 'alarm shift; exec @ARGV' 600 "$@" >"$W/o" 2>"$W/e"; local rc=$?
  echo "--- $n"; cat "$W/o"; echo "--- $n stderr"; tail -20 "$W/e"; echo "--- $n exit $rc"; }
echo "=== INIX-937IN HOST"; sw_vers; xcodebuild -version | head -1
DEV=$(xcode-select -p); echo "developer dir $DEV"
SDK=$(xcrun --sdk iphonesimulator --show-sdk-path)
XC=$(cd "$DEV/../.." && pwd); echo "xcode app $XC"
SK=$(find "$XC" -path "*SimulatorKit.framework/SimulatorKit" -not -path "*Versions/*" 2>/dev/null | head -1)
[ -n "$SK" ] || SK=$(find "$XC" -path "*SimulatorKit.framework/Versions/A/SimulatorKit" 2>/dev/null | head -1)
echo "=== INIX-937IN SIMULATORKIT ${SK:-none}"; export SIMKIT="$SK"
nm -gU "$SK" 2>&1 | grep -iE "indigo|HIDMessage|HIDClient|scroll|button|pinch|gesture|wheel|digitizer" | head -200
echo "=== INIX-937IN SIMULATORKIT STRINGS"; strings - "$SK" 2>/dev/null | grep -iE "indigo|legacyhid|HIDClient|sendWithMessage|IndigoHID|scroll|wheel" | sort -u | head -200
SH=$(find /Library/Developer/PrivateFrameworks/CoreSimulator.framework "$XC" /Library/Developer/CoreSimulator -path "*iphoneos*" -name SimulatorHID 2>/dev/null | head -1)
[ -n "$SH" ] || SH=$(find /Library/Developer/PrivateFrameworks/CoreSimulator.framework /Library/Developer/CoreSimulator -name SimulatorHID -type f 2>/dev/null | head -1)
echo "=== INIX-937IN SIMULATORHID ${SH:-none}"
if [ -n "$SH" ]; then otool -L "$SH" | head -30; echo "--- nm"; nm -gU "$SH" 2>&1 | head -80; echo "--- objc"; otool -ov "$SH" 2>&1 | grep -E "name 0x|Class|imp " | head -200; echo "--- strings"; strings - "$SH" | grep -iE "indigo|registration|hid|port|mach|upstream|bootstrap|service" | sort -u | head -200; fi
step hidtap xcrun clang --target=arm64-apple-ios17.0-simulator -isysroot "$SDK" -dynamiclib -O1 -fobjc-arc -framework Foundation -framework CoreGraphics -lobjc \
  -o "$W/hidtap.dylib" scripts/darwinuser/fixtures/hidtap812.m
step hidtapsign codesign -s - -f "$W/hidtap.dylib"
step hidsend xcrun clang -O1 -fobjc-arc -framework Foundation -framework CoreGraphics -o "$W/hidsend" scripts/darwinuser/fixtures/hidsend937.m
mkdir -p "$W/TouchProbe.app"; cp scripts/darwinuser/fixtures/touchprobe-Info.plist "$W/TouchProbe.app/Info.plist"
step build xcrun clang --target=arm64-apple-ios16.0-simulator -isysroot "$SDK" -fobjc-arc -framework UIKit -framework Foundation -framework CoreGraphics \
  -o "$W/TouchProbe.app/TouchProbe" scripts/darwinuser/fixtures/touchprobe.m
step sign codesign -s - -f "$W/TouchProbe.app"
run_case() {
CN=$1
RT=$(xcrun simctl list runtimes | grep -o 'com.apple.CoreSimulator.SimRuntime.iOS-27-0' | head -1); echo "runtime $RT"
U=$(xcrun simctl create inix-937in com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro "$RT"); echo "=== INIX-937IN DEVICE $U"
xcrun simctl bootstatus "$U" -b >/dev/null 2>&1
TAPDIR="$W/tap.$CN"; mkdir -p "$TAPDIR"; chmod 777 "$TAPDIR"; export INIX_TAP_DIR="$TAPDIR"
step list0 xcrun simctl spawn "$U" launchctl list
cp "$W/o" "$W/list0"
P=$(awk '$3 == "com.apple.backboardd" && $1 ~ /^[0-9]+$/ {print $1; exit}' "$W/list0"); echo "=== INIX-937IN backboardd PID ${P:-none}"
ok=
for D in user/501 system gui/501; do
  perl -e 'alarm shift; exec @ARGV' 60 xcrun simctl spawn "$U" launchctl debug "$D/com.apple.backboardd" --environment DYLD_INSERT_LIBRARIES="$W/hidtap.dylib" INIX_TAP_DIR="$TAPDIR" >"$W/d" 2>&1
  rc=$?; echo "--- debug $D exit $rc"; head -5 "$W/d"
  if [ $rc -eq 0 ]; then ok=$D; break; fi
done
echo "=== INIX-937IN DEBUG domain ${ok:-none}"
[ -n "$ok" ] && [ -n "$P" ] && kill "$P"
sleep 25
step list1 xcrun simctl spawn "$U" launchctl list
step bootstatus xcrun simctl bootstatus "$U" -b
step install xcrun simctl install "$U" "$W/TouchProbe.app"
perl -e 'alarm 400; exec @ARGV' xcrun simctl launch --console-pty "$U" uk.co.dynacom.inix.touchprobe > "$W/tp.$CN.txt" 2>&1 &
L=$!
for i in $(seq 1 60); do grep -q "touchprobe: scene connected" "$W/tp.$CN.txt" 2>/dev/null && break; sleep 1; done
sleep 4
echo "=== INIX-937IN PROBE BEFORE"; cat "$W/tp.$CN.txt"
hs() { local n=$1; shift; echo "=== INIX-937IN HIDSEND $n"; perl -e 'alarm 60; exec @ARGV' "$W/hidsend" "$U" "$DEV" "$@"; echo "=== INIX-937IN HIDSEND $n exit $?"; }
M0=$(wc -l < "$W/tp.$CN.txt")
hs "scroll-$CN" window on scrollx IndigoHIDMessageForScrollEvent "$2" "$3" "$4" "$5" "$6" 1 sleep 2 window off
echo "=== INIX-937IN PROBE scroll-$CN"; tail -n +$((M0 + 1)) "$W/tp.$CN.txt"; M0=$(wc -l < "$W/tp.$CN.txt")
xcrun simctl spawn "$U" launchctl list 2>&1 | grep -i "backboardd" | sed "s/^/=== INIX-937IN backboardd after scroll-$CN: /"
hs "tap-after-$CN" window on tap 201 330 0 sleep 2 window off
echo "=== INIX-937IN PROBE tap-after-$CN"; tail -n +$((M0 + 1)) "$W/tp.$CN.txt"
for f in "$TAPDIR"/*.log; do [ -f "$f" ] || continue; echo "=== INIX-937IN TAP $CN $(basename "$f") $(wc -l < "$f") lines"; grep -E "size 192|size 384|size 512|^msgtap:.*(crash|abort|terminat)" "$f" | head -20 | cut -c1-200; done
kill $L 2>/dev/null; xcrun simctl terminate "$U" uk.co.dynacom.inix.touchprobe >/dev/null 2>&1
xcrun simctl shutdown "$U" >/dev/null 2>&1; xcrun simctl delete "$U"
}
#              name    arg0 dx dy dz arg1
run_case a-t32-dy40 0x32 0 -40 0 0
run_case b-t33-dy40 0x33 0 -40 0 0
run_case c-t32-arg1 0x32 0 -40 0 1
run_case d-t32-dx3-dz 0x32 3 -40 0.5 0
rm -rf "$W"; echo "=== INIX-937IN END"; exit 0
