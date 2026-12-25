#!/bin/bash
# 10.INIX-738 / 14.INIX-808 (render plan R2): runningboardd launches an app through launchd's job routines, the Linux side. The counterpart
# of scripts/darwinuser/rbs738.sh (the Mac, `simctl launch` of RBSProbe.app). Here sim-launch starts the runtime's backboardd and
# runningboardd under lshost, then RBLaunch.app (fixtures/rblaunch.m, signed with SpringBoard's launch and runningboard entitlements, read
# from the runtime's SpringBoard) asks runningboardd for RBSProbe as FrontBoard does (RBSLaunchRequest). runningboardd submits the app's
# job to launchd (lshost: 0x3e8 submit-and-start spawns it) and asks for its attrs (0x2c8). RBSProbe prints what RunningBoard says about it.
#   bash scripts/darwinuser/rbs738_linux.sh OUT_DIR      (the consumer entry's sim-launch environment: env.sh of the setup action)
# Writes OUT_DIR/rbs738.txt, between "===== RBS738 BEGIN =====" and "===== RBS738 END =====" as rbs738.sh does; rbs738_eq.py compares.
set -uo pipefail
OUT=${1:?out dir}; mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
HERE=$(cd "$(dirname "$0")" && pwd)
: "${INIX_CLANG:?}" "${INIX_SDK_IPHONESIMULATOR:?}" "${INIX_RCODESIGN:?}" "${SIMROOT:?}"
BID=uk.co.dynacom.inix.rbsprobe; LID=uk.co.dynacom.inix.rblaunch
W=$OUT/work; rm -rf "$W"; mkdir -p "$W"
cc() { "$INIX_CLANG" --target=arm64-apple-ios17.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" -fobjc-arc -framework Foundation -fuse-ld=lld -O1 "$@"; }
app() { # app NAME BUNDLE_ID SOURCE [ENTITLEMENTS]
  local a=$W/$1.app; mkdir -p "$a"
  # entitlements twice, as SpringBoard carries them: the __entitlements section a simulator process is checked by, and the signature
  cc ${4:+-Wl,-sectcreate,__TEXT,__entitlements,"$4"} -o "$a/$1" "$3" || exit 1
  python3 -I - "$a/Info.plist" "$1" "$2" <<'EOF'
import plistlib, sys
plistlib.dump({"CFBundleExecutable": sys.argv[2], "CFBundleIdentifier": sys.argv[3], "CFBundleName": sys.argv[2], "CFBundlePackageType": "APPL",
               "CFBundleShortVersionString": "1.0", "CFBundleVersion": "1", "CFBundleSupportedPlatforms": ["iPhoneSimulator"],
               "MinimumOSVersion": "17.0"}, open(sys.argv[1], "wb"))
EOF
  "$INIX_RCODESIGN" sign ${4:+--entitlements-xml-file "$4"} "$a" > "$W/$1.sign.log" 2>&1 || { cat "$W/$1.sign.log"; exit 1; }
}
# SpringBoard's entitlements as its binary carries them (a plist in its data), only the launch and runningboard keys
python3 -I - "$SIMROOT/System/Library/CoreServices/SpringBoard.app/SpringBoard" "$W/rblaunch.entitlements" <<'EOF' || exit 1
import plistlib, re, sys
b = open(sys.argv[1], "rb").read()
best = {}
for m in re.finditer(rb"<\?xml[^>]*>\s*<!DOCTYPE plist.*?</plist>", b, re.S):
    try: d = plistlib.loads(m.group(0))
    except Exception: continue
    if isinstance(d, dict) and len(d) > len(best): best = d
keep = {k: v for k, v in best.items() if "launch" in k.lower() or k.startswith("com.apple.runningboard.")}
if "com.apple.frontboard.launchapplications" not in keep: sys.exit("SpringBoard: no launch entitlements found")
plistlib.dump(keep, open(sys.argv[2], "wb"))
print("rblaunch entitlements: %d of SpringBoard's %d" % (len(keep), len(best)))
EOF
app RBSProbe "$BID" "$HERE/fixtures/rbsprobe.m"
app RBLaunch "$LID" "$HERE/fixtures/rblaunch.m" "$W/rblaunch.entitlements"
# the consumer entry's catalogue with runningboardd as a launch daemon beside backboardd
python3 -I - "${INIX_SIM_CATALOGUE:-$HERE/coresim_catalogue.json}" "$W/catalogue.json" <<'EOF'
import json, sys
c = json.load(open(sys.argv[1])); d = c.setdefault("launchDaemons", [])
if "com.apple.runningboardd" not in d: d.append("com.apple.runningboardd")
json.dump(c, open(sys.argv[2], "w"))
EOF
export SIM_LAUNCH_HOME=$W/devices
rc=0
INIX_SIM_CATALOGUE=$W/catalogue.json timeout 1200 python3 -I "$HERE/simlaunch.py" --timeout 900 --alive 30 --wait-for "rblaunch: done" \
  "$W/RBLaunch.app" "$BID" "$W/RBSProbe.app/RBSProbe" 60 > "$W/sim-launch.out" 2> "$W/sim-launch.err" || rc=$?
log=$(ls -t "$W"/devices/*/Logs/launch-$LID.log 2>/dev/null | head -n 1)
{
  echo "===== RBS738 BEGIN ====="
  echo "== linux sim-launch rc $rc"
  echo "== probe"
  grep -E '^(rbsprobe|rbs|osl|wire): ' "$log" 2>/dev/null | grep -v '^osl: ivar '
  echo "== rblaunch"
  grep -E '^rblaunch: ' "$W/sim-launch.out"
  echo "== lshost"
  grep -E '^lshost: (job |service pid |routine 0x[0-9a-f]+ (from|refused)|entitlements of |spawned .*/runningboardd pid )' "$log" 2>/dev/null | sed "s#$W#WORK#g"
  grep -c 'Darwin process got signal' "$log" 2>/dev/null | sed 's/^/crashes /'
  echo "===== RBS738 END ====="
} > "$OUT/rbs738.txt"
cat "$OUT/rbs738.txt"
