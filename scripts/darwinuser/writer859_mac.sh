#!/bin/bash
# 10.INIX-859: who writes <device data>/Library/Preferences/Logging/com.apple.diagnosticd.filter.plist on the Mac, and when. R3 58h (run 44117997385):
# the folder is empty after `simctl create` and holds the file (62 bytes, {global = 0x900070000}, sha256 d99102bf...) after boot. In the runtime only
# /usr/libexec/diagnosticd names the domain com.apple.diagnosticd.filter (its job sets __CFPREFERENCES_AVOID_DAEMON=1). Here, on an iPhone 17 Pro of
# the newest iOS runtime: the tree after create; the boot (`simctl boot`, no bootstatus) with fs_usage on the file's path (if sudo needs no password)
# and a 0.1 s poll that notes when the file appears and which diagnosticd runs then; diagnosticd's log lines (log show in the device); the file's
# bytes; then the file removed and diagnosticd restarted (launchctl kickstart -k): is it written again, with what; then a `log stream` client.
# Lines between "===== WRITER859 BEGIN =====" and "===== WRITER859 END =====". Dispatch:
#   gh workflow run xctest-oracle.yml -f ref=<full sha> -f script=scripts/darwinuser/writer859_mac.sh -f runner=xcode27
set +e
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
W=$(mktemp -d)
sw_vers -productVersion; xcodebuild -version | head -1
rt=$(to 60 xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["identifier"])')
U=$(to 60 xcrun simctl create "writer859-${GITHUB_RUN_ID:-local}-$$" "iPhone 17 Pro" "$rt") || exit 1
trap 'to 60 xcrun simctl shutdown "$U" >/dev/null 2>&1; to 60 xcrun simctl delete "$U"; rm -rf "$W"' EXIT
DATA="$HOME/Library/Developer/CoreSimulator/Devices/$U/data"; L="$DATA/Library/Preferences/Logging"; F="$L/com.apple.diagnosticd.filter.plist"
now() { python3 -c 'import time; print("%.3f" % time.time())'; }
show() { # TAG
  if [ -f "$F" ]; then echo "$1: present, $(stat -f '%z bytes, birth %SB, modified %Sm' -t '%H:%M:%S' "$F"), sha256 $(shasum -a 256 "$F" | cut -c1-64)"
    plutil -p "$F" | tr '\n' ' '; echo; echo "base64 $(base64 < "$F")"; else echo "$1: absent"; fi; }
echo "===== WRITER859 BEGIN ====="
echo "runtime $rt"
echo "after create: $(find "$L" 2>/dev/null | sed "s#$DATA/##" | tr '\n' ' ')"
show "after create"
fsu=no
if sudo -n true 2>/dev/null; then
  fsu=yes; sudo -n perl -e 'alarm 240; exec @ARGV' fs_usage -w -f pathname > "$W/fsu" 2>&1 & FSU=$!
  sleep 2
fi
echo "fs_usage: $fsu"
( end=$(( $(date +%s) + 200 )); while [ "$(date +%s)" -lt "$end" ]; do
    if [ -f "$F" ]; then echo "file appeared at $(now)"; pgrep -lf "RuntimeRoot/usr/libexec/diagnosticd" | sed 's/^/  diagnosticd running: /'
      for p in $(pgrep -f "RuntimeRoot/usr/libexec/diagnosticd"); do ps -o pid=,lstart=,ppid= -p "$p" | sed 's/^/  diagnosticd pid, start, ppid: /'; done; break; fi
    sleep 0.1; done ) > "$W/poll" 2>&1 & POLL=$!
echo "boot at $(now)"
to 120 xcrun simctl boot "$U"; echo "boot returned at $(now)"
to 240 xcrun simctl bootstatus "$U" >/dev/null 2>&1; echo "bootstatus returned at $(now)"
wait $POLL; cat "$W/poll"
show "after boot"
if [ $fsu = yes ]; then sleep 1; sudo -n kill "$FSU" 2>/dev/null; wait "$FSU" 2>/dev/null
  echo "fs_usage lines naming the file:"; grep -a "diagnosticd.filter" "$W/fsu" | head -40; echo "fs_usage lines naming Preferences/Logging:"; grep -a "Preferences/Logging" "$W/fsu" | grep -av "diagnosticd.filter" | head -20; fi
echo "diagnosticd log (System mode, filter, prefs):"
to 120 xcrun simctl spawn "$U" log show --last 10m --info --debug --style compact --predicate 'process == "diagnosticd"' 2>&1 | grep -aiE "mode|filter|pref|client" | head -40
echo "log config: $(to 60 xcrun simctl spawn "$U" log config --status 2>&1 | tr '\n' ' ')"
rm -f "$F"; show "removed"
to 60 xcrun simctl spawn "$U" launchctl kickstart -k system/com.apple.diagnosticd; echo "kickstart rc $?"
sleep 20; show "20 s after diagnosticd restart"
to 15 xcrun simctl spawn "$U" log stream --level debug > /dev/null 2>&1; echo "log stream client ran 15 s"
sleep 3; show "after a log stream client"
echo "log config at the end: $(to 60 xcrun simctl spawn "$U" log config --status 2>&1 | tr '\n' ' ')"
echo "===== WRITER859 END ====="
exit 0
