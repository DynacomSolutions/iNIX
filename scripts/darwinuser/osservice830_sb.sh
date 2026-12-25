#!/bin/bash
# 14.INIX-830 for R3 (14.INIX-809): what SpringBoard does after runningboardd refuses its launch request for
# osservice<com.apple.CoreSimulator.bridge> ("Client not authorized"), and then the third-party app's own launch, on the Mac only.
# SpringBoard's and runningboardd's logs at debug level (subsystems com.apple.FrontBoard, com.apple.runningboard, com.apple.SpringBoard),
# from the bridge's restart (kickstart -k) through `simctl launch` of an installed app (fixtures/rbsprobe.m, bundle
# uk.co.dynacom.inix.rbsprobe) until it has a scene. No logger inserted: log stream only.
# Dispatch: gh workflow run xctest-oracle.yml -f ref=BRANCH -f runner=xcode27 -f script=scripts/darwinuser/osservice830_sb.sh
# Output between "===== SB830 BEGIN =====" and "===== SB830 END =====" (docs/research/artifacts/inix-830/mac-oracle-sb-RUN.txt).
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
W=${RUNNER_TEMP:-/tmp}/sb830; rm -rf "$W"; mkdir -p "$W"
BID=uk.co.dynacom.inix.rbsprobe
A=$W/RBSProbe.app; mkdir -p "$A"
xcrun -sdk iphonesimulator clang -target arm64-apple-ios17.0-simulator -fobjc-arc -framework Foundation -o "$A/RBSProbe" "$HERE/fixtures/rbsprobe.m" || exit 1
python3 - "$A/Info.plist" "$BID" <<'EOF'
import plistlib, sys
plistlib.dump({"CFBundleExecutable": "RBSProbe", "CFBundleIdentifier": sys.argv[2], "CFBundleName": "RBSProbe", "CFBundlePackageType": "APPL",
               "CFBundleShortVersionString": "1.0", "CFBundleVersion": "1", "CFBundleSupportedPlatforms": ["iPhoneSimulator"], "MinimumOSVersion": "17.0"},
              open(sys.argv[1], "wb"))
EOF
codesign -f -s - "$A" >/dev/null 2>&1
rt=$(xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["identifier"])')
udid=$(xcrun simctl create sb830 "iPhone 17 Pro" "$rt" 2>/dev/null || xcrun simctl create sb830 com.apple.CoreSimulator.SimDeviceType.iPhone-16 "$rt")
xcrun simctl boot "$udid"; timeout 600 xcrun simctl bootstatus "$udid" -b >/dev/null 2>&1
lp=; trap '[ -n "$lp" ] && kill "$lp" 2>/dev/null; xcrun simctl shutdown "$udid" >/dev/null 2>&1; xcrun simctl delete "$udid" >/dev/null 2>&1' EXIT
sleep 10
S() { xcrun simctl spawn "$udid" "$@"; }
xcrun simctl install "$udid" "$A"
echo "===== SB830 BEGIN ====="
echo "== runtime $rt"; sw_vers -productVersion | sed 's/^/macos /'
BL=$(S launchctl list | awk '$3 ~ /CoreSimulator\.bridge/ {print $3; exit}'); BL=${BL:-com.apple.CoreSimulator.bridge}
for s in com.apple.FrontBoard com.apple.runningboard com.apple.SpringBoard; do S log config --subsystem $s --mode "level:debug" 2>&1 | sed "s/^/== log config $s: /"; done
S log stream --level debug --style compact --predicate 'process == "SpringBoard" OR process == "runningboardd"' > "$W/stream.txt" 2>&1 & lp=$!
sleep 5
echo "== $(date +%H:%M:%S.%N | cut -c1-12) kickstart -k $BL: $(S launchctl kickstart -k "user/501/$BL" 2>&1; echo rc $?)"
sleep 15
bp=$(S launchctl list | awk -v l="$BL" '$3 == l {print $1}'); echo "== bridge pid $bp"
echo "== $(date +%H:%M:%S.%N | cut -c1-12) launch $BID: $(xcrun simctl launch "$udid" "$BID" 120 2>&1)"
sleep 20
kill "$lp" 2>/dev/null; wait "$lp" 2>/dev/null; lp=
echo "== stream lines $(wc -l < "$W/stream.txt")"
python3 - "$W/stream.txt" "$bp" "$BL" "$BID" <<'EOF'
import re, sys
ls = open(sys.argv[1], errors="replace").read().splitlines(); bp, bl, bid = sys.argv[2], sys.argv[3], sys.argv[4]
pat = re.compile("|".join(re.escape(k) for k in [bl, bid, "CoreSimulatorBridge"] + ([":%s]" % bp, "pid %s " % bp] if bp else []))
       + r"|not authorized|[Ll]aunch request|[Rr]etry|[Rr]etrying|[Ff]allback|Scene .*created|[Ff]oreground|requiredExistingProcess|UIKitApplication", re.I)
n = 0
for l in ls:
    if pat.search(l) and ("SpringBoard[" in l or "runningboardd[" in l):
        n += 1
        if n <= 1500: print("== " + l[:600])
print("== %d matching lines" % n)
EOF
for s in com.apple.FrontBoard com.apple.runningboard com.apple.SpringBoard; do S log config --subsystem $s --reset >/dev/null 2>&1; done
bash "$HERE/ffcheck837_mac.sh" "$udid" 2>&1   # 14.INIX-837: the two inferred feature-flag rules
echo "===== SB830 END ====="
