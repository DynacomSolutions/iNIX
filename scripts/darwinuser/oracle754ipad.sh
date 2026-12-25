#!/bin/bash
# 10.INIX-754: what an iPad simulator gives a process, for sim-launch's iPad device type. Device type iPad Pro (12.9-inch) (4th generation),
# whose display R1 (14.INIX-807) measured on the Mac: 2048x2732, dot pitch 264. Recorded:
#   - the device type's own files: Contents/Resources/profile.plist and capabilities.plist (and the iPhone 17 Pro's, which sim-launch
#     uses today), as plutil -p and as XML; `simctl list -j devicetypes` for both;
#   - the SIMULATOR_* environment of a process spawned in the booted iPad (fixtures/simprobe.c);
#   - what UIKit reports there (fixtures-free probe below): userInterfaceIdiom, model, screen bounds, nativeBounds, scale.
# Only Apple's command-line tools are run; nothing is disassembled. Workflow xctest-oracle.yml (runner xcode27). Output between "=== INIX-754" markers.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
W=$(mktemp -d)
step() { local n=$1; shift; to 300 "$@" >"$W/o" 2>"$W/e"; local rc=$?; echo "--- $n"; cat "$W/o"; echo "--- $n stderr"; cat "$W/e"; echo "--- $n exit $rc"; }
echo "=== INIX-754 HOST"; sw_vers; xcodebuild -version; uname -m

echo "=== INIX-754 BUILD"
SDK=$(xcrun --sdk iphonesimulator --show-sdk-path)
CC="xcrun --sdk iphonesimulator clang -target arm64-apple-ios18.0-simulator -isysroot $SDK -O1"
$CC -o "$W/simprobe" scripts/darwinuser/fixtures/simprobe.c && codesign -f -s - "$W/simprobe"
cat > "$W/idiom.m" <<'EOF'
#import <UIKit/UIKit.h>
int main(void) {
    @autoreleasepool {
        UIDevice *d = [UIDevice currentDevice];
        printf("idiom %ld model %s localizedModel %s systemName %s systemVersion %s\n", (long)d.userInterfaceIdiom, d.model.UTF8String,
               d.localizedModel.UTF8String, d.systemName.UTF8String, d.systemVersion.UTF8String);
        UIScreen *s = [UIScreen mainScreen];
        printf("screen bounds %.0fx%.0f nativeBounds %.0fx%.0f scale %.1f nativeScale %.1f\n", s.bounds.size.width, s.bounds.size.height,
               s.nativeBounds.size.width, s.nativeBounds.size.height, s.scale, s.nativeScale);
    }
    return 0;
}
EOF
$CC -fobjc-arc -framework UIKit -framework Foundation -o "$W/idiom" "$W/idiom.m" && codesign -f -s - "$W/idiom"
ls -l "$W/simprobe" "$W/idiom"

echo "=== INIX-754 DEVICETYPES"
P="$(xcode-select -p)/Platforms/iPhoneOS.platform/Library/Developer/CoreSimulator/Profiles/DeviceTypes"
[ -d "$P" ] || P=/Library/Developer/CoreSimulator/Profiles/DeviceTypes
DTJ=$(xcrun simctl list -j devicetypes)
for N in "iPad Pro (12.9-inch) (4th generation)" "iPhone 17 Pro"; do
  echo "--- devicetype $N"
  python3 -c 'import json,sys;n=sys.argv[1];print(json.dumps([x for x in json.load(sys.stdin)["devicetypes"] if x["name"]==n],indent=2,sort_keys=True))' "$N" <<<"$DTJ"
  B=$(python3 -c 'import json,sys;n=sys.argv[1];print([x for x in json.load(sys.stdin)["devicetypes"] if x["name"]==n][0]["bundlePath"])' "$N" <<<"$DTJ")
  echo "bundle $B"; (cd "$B" && find . -type f | sort | while read f; do echo "DTFILE $f $(stat -f %z "$f")"; done)
  for F in profile.plist capabilities.plist; do
    echo "--- $N $F"; plutil -convert xml1 -o - "$B/Contents/Resources/$F"
  done
done

echo "=== INIX-754 IPAD"
RT=$(xcrun simctl list -j runtimes | python3 -c 'import json,sys;print([x for x in json.load(sys.stdin)["runtimes"] if x["isAvailable"] and x["identifier"].endswith("iOS-27-0")][0]["identifier"])')
echo "runtime $RT"
step create xcrun simctl create inix-754-ipad "iPad Pro (12.9-inch) (4th generation)" "$RT"; U=$(tr -d '\n' <"$W/o")
step boot xcrun simctl boot "$U"
step bootstatus xcrun simctl bootstatus "$U" -b
step spawn xcrun simctl spawn "$U" "$W/simprobe"
step idiom xcrun simctl spawn "$U" "$W/idiom"
D="$HOME/Library/Developer/CoreSimulator/Devices/$U"
echo "--- device.plist"; plutil -p "$D/device.plist"
step shutdown xcrun simctl shutdown "$U"
step delete xcrun simctl delete "$U"
echo "=== INIX-754 END"
