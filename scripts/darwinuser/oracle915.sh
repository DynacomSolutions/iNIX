#!/bin/bash
# 14.INIX-915: Mac oracle, read only on the Mac: does the app's launch wait on splashboardd before its first frame?
# One throwaway iPhone 17 Pro of the iOS 27.0 runtime. ScreenProbe (scripts/darwinuser/fixtures/screenprobe.m) launches four times:
#   p1-cold     first launch after boot (splashboardd starts on demand)
#   p2-warm     terminate, launch again
#   p3-stopped  splashboardd frozen with SIGSTOP (host pid, exact), then launch: a launch that waits on it stalls
#   p4-gone     splashboardd booted out and killed, then launch: nothing can answer
# For each pass it records the console of ScreenProbe with host time stamps ("started" = main entered, "connect" = scene connected,
# "active" = scene foregroundActive, the proxy for the first frame) and `log stream` for splashboardd, SpringBoard, FrontBoard,
# backboardd and runningboardd. It prints launch-to-started, launch-to-connect and launch-to-active in ms.
# Workflow xctest-oracle.yml (runner xcode27), script scripts/darwinuser/oracle915.sh. Output between "=== INIX-915" markers.
# Only Apple's command-line tools run; nothing is disassembled. The device is deleted at the end.
set +e
cd "$(dirname "$0")/../.." || exit 1
W=$(mktemp -d)
STAMP='use Time::HiRes qw(time); use POSIX qw(strftime); $|=1; while (<STDIN>) { my $t = time; printf "%.3f %s.%03d %s", $t, strftime("%Y-%m-%d %H:%M:%S", localtime($t)), ($t - int($t)) * 1000, $_ }'
now() { perl -MTime::HiRes=time -e 'printf "%.3f\n", time'; }
step() { local n=$1; shift; perl -e 'alarm shift; exec @ARGV' 300 "$@" >"$W/o" 2>"$W/e"; local rc=$?
  echo "--- $n"; cat "$W/o"; echo "--- $n stderr"; tail -20 "$W/e"; echo "--- $n exit $rc"; }
PRED_SPLASH='process == "splashboardd" OR senderImagePath CONTAINS[c] "splashboard" OR eventMessage CONTAINS[c] "splashboard" OR eventMessage CONTAINS[c] "launchimage" OR eventMessage CONTAINS[c] "launch image"'
PRED_WIDE='process == "SpringBoard" OR process == "backboardd" OR process == "runningboardd" OR process == "ScreenProbe" OR subsystem BEGINSWITH[c] "com.apple.frontboard"'
ID=uk.co.dynacom.inix.screenprobe
U=; SPID=; LP1=; LP2=
cleanup() {
  [ -n "$SPID" ] && kill -CONT "$SPID" 2>/dev/null
  [ -n "$LP1" ] && kill "$LP1" 2>/dev/null; [ -n "$LP2" ] && kill "$LP2" 2>/dev/null
  if [ -n "$U" ]; then xcrun simctl shutdown "$U" >/dev/null 2>&1; xcrun simctl delete "$U" >/dev/null 2>&1; fi
  rm -rf "${W:?}"
}
trap cleanup EXIT
splash_pid() { xcrun simctl spawn "$U" launchctl list 2>/dev/null | awk '$3 ~ /splashboard/ && $1 ~ /^[0-9]+$/ {print $1; exit}'; }
splash_state() { echo "--- $1 launchctl list (splash)"; xcrun simctl spawn "$U" launchctl list 2>&1 | grep -i splash || echo "none";
  echo "--- $1 launchctl print com.apple.splashboard"; xcrun simctl spawn "$U" launchctl print system/com.apple.splashboard 2>&1 | head -40; }
# run_pass NAME: log streams on, launch ScreenProbe with a 35 s console, report.
run_pass() {
  local N=$1
  xcrun simctl spawn "$U" log stream --level debug --style syslog --predicate "$PRED_SPLASH" >"$W/$N.splash.log" 2>&1 & LP1=$!
  xcrun simctl spawn "$U" log stream --level debug --style syslog --predicate "$PRED_WIDE" >"$W/$N.wide.log" 2>&1 & LP2=$!
  sleep 4
  local T0; T0=$(now)
  perl -e 'alarm 35; exec @ARGV' xcrun simctl launch --console-pty "$U" "$ID" 2>&1 | perl -e "$STAMP" >"$W/$N.app.txt"
  local T1; T1=$(now)
  sleep 2
  kill "$LP1" "$LP2" 2>/dev/null; LP1=; LP2=
  echo "=== INIX-915 PASS $N"
  echo "launch command start epoch $T0, end epoch $T1"
  echo "--- $N app console (epoch, local time, line)"; grep -v ' ax ' "$W/$N.app.txt" | head -60
  for k in started "connect scene" "active scene"; do
    awk -v t0="$T0" -v k="screenprobe: $k" -v n="$k" 'index($0, k) { printf "%s: %.0f ms after launch command\n", n, ($1 - t0) * 1000; found = 1; exit } END { if (!found) print n ": NOT SEEN" }' "$W/$N.app.txt"
  done
  echo "--- $N splashboardd log: $(wc -l <"$W/$N.splash.log" | tr -d ' ') lines"; head -150 "$W/$N.splash.log"
  echo "--- $N SpringBoard, FrontBoard, backboardd, runningboardd log: $(wc -l <"$W/$N.wide.log" | tr -d ' ') lines in total; lines about launch, snapshot, splash, scene, ScreenProbe:"
  grep -i -E 'launch|snapshot|splash|scene|ScreenProbe|transition|activat|first|draw' "$W/$N.wide.log" | head -250
  splash_state "$N after"
}

echo "=== INIX-915 HOST"; sw_vers; xcodebuild -version | head -1
xcrun simctl list runtimes | grep -i ios
SIM=$(xcrun --sdk iphonesimulator --show-sdk-path)
mkdir -p "$W/ScreenProbe.app"; cp scripts/darwinuser/fixtures/screenprobe-Info.plist "$W/ScreenProbe.app/Info.plist"
step build-screenprobe xcrun clang --target=arm64-apple-ios16.0-simulator -isysroot "$SIM" -fobjc-arc -framework UIKit -framework Foundation -framework CoreGraphics \
  -o "$W/ScreenProbe.app/ScreenProbe" scripts/darwinuser/fixtures/screenprobe.m
step sign-screenprobe codesign -s - -f "$W/ScreenProbe.app"
RT=$(xcrun simctl list runtimes | grep -o 'com.apple.CoreSimulator.SimRuntime.iOS-27-0' | head -1); echo "runtime $RT"
U=$(xcrun simctl create inix-915 com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro "$RT"); echo "device $U"
[ -z "$U" ] && { echo "=== INIX-915 NO DEVICE"; echo "=== INIX-915 END"; exit 0; }
xcrun simctl bootstatus "$U" -b >/dev/null 2>&1
step install xcrun simctl install "$U" "$W/ScreenProbe.app"
splash_state before

run_pass p1-cold

xcrun simctl terminate "$U" "$ID" >/dev/null 2>&1; sleep 3
run_pass p2-warm

# p3: freeze splashboardd (exact host pid). If it has exited, one launch starts it again first.
xcrun simctl terminate "$U" "$ID" >/dev/null 2>&1; sleep 2
SPID=$(splash_pid)
if [ -z "$SPID" ]; then
  xcrun simctl launch "$U" "$ID" >/dev/null 2>&1; sleep 8; SPID=$(splash_pid)
  xcrun simctl terminate "$U" "$ID" >/dev/null 2>&1; sleep 2
fi
echo "=== INIX-915 splashboardd pid before p3: ${SPID:-none}"
if [ -n "$SPID" ]; then kill -STOP "$SPID"; echo "kill -STOP $SPID rc $?"; fi
run_pass p3-stopped
if [ -n "$SPID" ]; then kill -CONT "$SPID"; echo "kill -CONT $SPID rc $?"; fi

# p4: splashboardd removed. bootout, disable and kill; the output shows which of them worked.
xcrun simctl terminate "$U" "$ID" >/dev/null 2>&1; sleep 2
echo "=== INIX-915 remove splashboardd"
for c in "bootout system/com.apple.splashboard" "disable system/com.apple.splashboard"; do
  echo "--- launchctl $c"; xcrun simctl spawn "$U" launchctl $c 2>&1; echo "rc $?"
done
P=$(splash_pid); [ -n "$P" ] && { kill -9 "$P"; echo "kill -9 $P rc $?"; sleep 1; }
SPID=
splash_state p4-before
run_pass p4-gone

echo "=== INIX-915 END"; exit 0
