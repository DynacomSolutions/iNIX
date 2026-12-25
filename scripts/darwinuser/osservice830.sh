#!/bin/bash
# 14.INIX-830: launchd's attrs (0x2c8) and RunningBoard's identity for launchd daemons' processes, the Mac side. Boots an iPhone simulator,
# finds SpringBoard, the CoreSimulator bridge, backboardd, runningboardd and lsd in its launchd (`launchctl list` through `simctl spawn`),
# and runs fixtures/osprobe.m in the device for their pids (ad hoc, no entitlements: launchd answers 144 for another pid; an ad hoc
# binary claiming com.apple.private.* is not spawned). Then the probe as a launchd daemon of the device asks about itself. Also
# `launchctl print` and the plists of SpringBoard's and the bridge's jobs.
# Dispatch: gh workflow run xctest-oracle.yml -f ref=BRANCH -f runner=xcode27 -f script=scripts/darwinuser/osservice830.sh
# Output between "===== OSS830 BEGIN =====" and "===== OSS830 END =====" (docs/research/artifacts/inix-830/mac-oracle-RUN.txt).
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
W=${RUNNER_TEMP:-/tmp}/oss830; rm -rf "$W"; mkdir -p "$W"
xcrun -sdk iphonesimulator clang -target arm64-apple-ios17.0-simulator -fobjc-arc -framework Foundation -o "$W/osprobe" "$HERE/fixtures/osprobe.m" || exit 1
codesign -f -s - "$W/osprobe" >/dev/null 2>&1
rt=$(xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["identifier"])')
udid=$(xcrun simctl create oss830 "iPhone 17 Pro" "$rt" 2>/dev/null || xcrun simctl create oss830 com.apple.CoreSimulator.SimDeviceType.iPhone-16 "$rt")
xcrun simctl boot "$udid"; xcrun simctl bootstatus "$udid" -b >/dev/null
trap 'xcrun simctl shutdown "$udid" >/dev/null 2>&1; xcrun simctl delete "$udid" >/dev/null 2>&1' EXIT
sleep 10
xcrun simctl spawn "$udid" launchctl list > "$W/list.txt" 2>&1
echo "===== OSS830 BEGIN ====="
echo "== runtime $rt"; sw_vers -productVersion | sed 's/^/macos /'
echo "== launchctl list (selected)"
grep -E "SpringBoard|CoreSimulator\.bridge|backboardd|runningboardd|com\.apple\.lsd$|^PID" "$W/list.txt"
args=""
for l in com.apple.SpringBoard com.apple.CoreSimulator.bridge com.apple.backboardd com.apple.runningboardd com.apple.lsd; do
  p=$(awk -v l="$l" '$3 == l && $1 ~ /^[0-9]+$/ {print $1; exit}' "$W/list.txt")
  echo "== $l pid ${p:-none}"
  [ -n "$p" ] && args="$args $p=$l"
done
for l in com.apple.SpringBoard com.apple.CoreSimulator.bridge; do
  echo "== launchctl print $l"
  for dom in "user/$(xcrun simctl spawn "$udid" id -u 2>/dev/null || echo 501)" system; do
    xcrun simctl spawn "$udid" launchctl print "$dom/$l" 2>&1 | head -60 | grep -vE "^\s*$" && break
  done
done
echo "== osprobe (no entitlements)"
xcrun simctl spawn "$udid" "$W/osprobe" $args 2>&1
echo "== spawn types"
for l in com.apple.SpringBoard com.apple.CoreSimulator.bridge com.apple.backboardd com.apple.runningboardd com.apple.lsd; do
  echo "$l: $(xcrun simctl spawn "$udid" launchctl print "user/501/$l" 2>&1 | grep -E "^\s*(spawn type|properties) =" | tr -d '\t' | tr '\n' ';')"
done
echo "== job plists"
for l in com.apple.SpringBoard com.apple.CoreSimulator.bridge; do
  pl=$(xcrun simctl spawn "$udid" launchctl print "user/501/$l" 2>/dev/null | sed -n 's/^\tpath = //p' | head -1)
  echo "== plist $l: $pl"; [ -n "$pl" ] && plutil -p "$pl" 2>&1 | head -60
done
# the probe as a launchd daemon of the device (bootstrapped into user/501 like the bridge), asking about itself: launchd's 0x2c8 answer for
# a daemon and RunningBoard's identity for it, with no entitlement. RootedSimulatorPath: the program is a host path, as the bridge's plist has it
# (without it launchd_sim puts the runtime root in front: run 43594297202).
#'s identity for it, with no entitlement
for v in ${OSS830_JOBS:-mach checkin many events}; do
  L=dev.inix.osprobe830.$v; P=$W/$L.plist; O=$W/$L.out; CK=""
  [ $v = checkin ] && CK="<string>-l</string><string>$L</string>"
  # 14.INIX-838: events: two LaunchEvents streams (notifyd.matching with a handler, distnoted.matching without) and a run-time one (xpc.activity)
  EV=""; [ $v = events ] && { CK="<string>-e</string><string>com.apple.notifyd.matching,com.apple.xpc.activity</string>"
    EV="<key>LaunchEvents</key><dict><key>com.apple.notifyd.matching</key><dict><key>dev.inix.osprobe830.n</key><dict><key>Notification</key><string>dev.inix.osprobe830.note</string></dict></dict><key>com.apple.distnoted.matching</key><dict><key>dev.inix.osprobe830.d</key><dict><key>Notification</key><string>dev.inix.osprobe830.dnote</string></dict></dict></dict>"; }
  { echo '<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">'
    echo "<plist version=\"1.0\"><dict><key>Label</key><string>$L</string><key>ProgramArguments</key><array><string>$W/osprobe</string><string>-o</string><string>$O</string>$CK<string>self=$L</string><string>label=$L</string></array>"
    echo "<key>RunAtLoad</key><true/><key>RootedSimulatorPath</key><true/>"
    # many: 48 more names of SpringBoard's length (14.INIX-830: lshost's reply for SpringBoard's 39 overflowed its buffer)
    echo "<key>MachServices</key><dict><key>$L</key><true/>$( [ $v = many ] && for i in $(seq -w 1 48); do printf '<key>%s.endpoint-with-a-name-as-long-as-springboards-%s</key><true/>' "$L" "$i"; done)</dict>"
    echo "$EV"
    echo "</dict></plist>"; } > "$P"
  echo "== daemon $L: bootstrap rc $(xcrun simctl spawn "$udid" launchctl bootstrap user/501 "$P" >/dev/null 2>&1; echo $?)"
  for _ in $(seq 60); do grep -q '^osp: done' "$O" 2>/dev/null && break; sleep 1; done
  cat "$O" 2>/dev/null
  xcrun simctl spawn "$udid" launchctl print "user/501/$L" 2>&1 | grep -E "^\s*(type|state|program|spawn type|domain|properties|runs|pid|last exit code|last terminating signal|stdout path) =" | head
  # the job after its process has exited (still loaded: state = not running), a running daemon, and a label never loaded, as runningboardd
  # looks them up (0x2cf), from a plain process
  echo "== look-ups after $L exited"
  xcrun simctl spawn "$udid" "$W/osprobe" "label=$L" label=com.apple.SpringBoard label=com.apple.CoreSimulator.bridge label=dev.inix.none830 2>&1 | grep -E "^osp: label"
  xcrun simctl spawn "$udid" launchctl bootout "user/501/$L" >/dev/null 2>&1
  echo "== look-up after bootout of $L"
  xcrun simctl spawn "$udid" "$W/osprobe" "label=$L" 2>&1 | grep -E "^osp: label"
done
echo "===== OSS830 END ====="
