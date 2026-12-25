#!/bin/bash
# 10.INIX-730 Mac oracle: the open, app translocation and lsappinfo cells of gatekeeper.yml on a notarised app the runner's macOS can open.
# 726's record (oracle726.sh) has `open` of the 591 IOSLab fail with -10825 (Mac Catalyst minos 27.0 on macOS 26.5), so its translocation and
# lsappinfo steps show nothing. This run uses 8.INIX-297's notarised MacLab (deployment target 26.0, the same Developer ID, recovered unchanged
# from 297's carrier commit 740ab55c), and asks the two inputs of SecTranslocateURLShouldRunTranslocated directly (probe sbx730).
# Usage: oracle730.sh DIR   (DIR holds MacLab.zip, MacLab.dmg, CatalystLab-notarised.dmg, tl726 and sbx730, the probes built on Linux)
# Prints one "== name ==" block per step; never exits early. Changes only the ephemeral job VM.
D=$(cd "$1" && pwd); W=$(mktemp -d); cd "$W" || exit 1
step() { printf '\n== %s ==\n' "$1"; shift; "$@" 2>&1 | sed "s#$W#\$W#g; s#/private\$W#\$W#g"; echo "exit: ${PIPESTATUS[0]}"; }
Q="0083;$(printf '%x' "$(date +%s)");Safari;"; QA="00c3;$(printf '%x' "$(date +%s)");Safari;"
APP=MacLab.app; EXE=Contents/MacOS/MacLab; export APP EXE W
running() { # how the app runs now: translocated or not, its path shape
  p=$(pgrep -f "/$APP/$EXE" | head -n 1)
  if [ -z "$p" ]; then echo "not running"; return; fi
  c=$(ps -o command= -p "$p")
  case "$c" in *AppTranslocation*) echo "running translocated";; *) echo "running from the original path";; esac
  echo "$c" | sed -E "s#AppTranslocation/[0-9A-F-]+/#AppTranslocation/<UUID>/#; s#/private/var/folders/[^/]+/[^/]+/#/private/var/folders/<user>/#; s#$W#\$W#g"
}
stop() { p=$(pgrep -f "/$APP/$EXE" | head -n 1); [ -n "$p" ] && { kill -TERM "$p"; sleep 1; }; killall CoreServicesUIAgent 2>/dev/null; sleep 1; }
lsinfo() { lsappinfo list | grep -i -A12 "\"MacLab\"" | grep -iE 'bundle path|executable path|pid = |arch|type|bundleID' | sed -E 's#AppTranslocation/[0-9A-F-]+/#AppTranslocation/<UUID>/#g; s#/private/var/folders/[^/]+/[^/]+/#/private/var/folders/<user>/#g; s#pid = [0-9]+#pid = <pid>#; s#ASN:0x[0-9a-f]+-0x[0-9a-f]+#ASN:<asn>#' | head -n 10; }

step host sh -c 'sw_vers; uname -m; spctl --status; id -u; csrutil status'
mkdir z && ditto -x -k "$D/MacLab.zip" z && step "zip unpack" ls z
for t in q qa u; do rm -rf "$t" && mkdir "$t" && ditto "z/$APP" "$t/$APP"; done
xattr -w -r com.apple.quarantine "$Q" "q/$APP"; xattr -w -r com.apple.quarantine "$QA" "qa/$APP"
step "build version" sh -c "otool -l z/$APP/$EXE | grep -A4 LC_BUILD_VERSION | head -n 5"

# the decision's inputs and SecTranslocateURLShouldRunTranslocated, on each copy
step "sbx730 quarantined, user approved, plain" "$D/sbx730" "$W/q/$APP" "$W/qa/$APP" "$W/u/$APP" /Applications /System/Applications/Calculator.app
step "tl726 quarantined" "$D/tl726" "$W/q/$APP"
step "tl726 user approved" "$D/tl726" "$W/qa/$APP"
step "tl726 plain" "$D/tl726" "$W/u/$APP"
# the attached quarantined dmg: the volume's files carry no attribute (726), yet translocation sees quarantine (726: value=1)
cp "$D/MacLab.dmg" m.dmg && xattr -w com.apple.quarantine "$Q" m.dmg
hdiutil attach -nobrowse -readonly -mountpoint "$W/mnt" m.dmg >/dev/null 2>&1
rm -rf dc && mkdir dc && ditto "mnt/$APP" "dc/$APP"
step "sbx730 on the volume and a ditto copy of it" "$D/sbx730" "$W/mnt/$APP" "$W/dc/$APP"
step "xattr of the ditto copy" sh -c "xattr -p com.apple.quarantine dc/$APP | cut -d';' -f1,3"
step "tl726 app on the volume" "$D/tl726" "$W/mnt/$APP"
hdiutil detach "$W/mnt" >/dev/null 2>&1
cp "$D/CatalystLab-notarised.dmg" c.dmg && xattr -w com.apple.quarantine "$Q" c.dmg
hdiutil attach -nobrowse -readonly -mountpoint "$W/cmnt" c.dmg >/dev/null 2>&1
rm -rf cu && mkdir cu && ditto "cmnt/IOSLab.app" "cu/IOSLab.app"
step "sbx730 IOSLab on its volume and its ditto copy" "$D/sbx730" "$W/cmnt/IOSLab.app" "$W/cu/IOSLab.app"
hdiutil detach "$W/cmnt" >/dev/null 2>&1

# LaunchServices: open of each copy, the state 5 s later, lsappinfo, then SIGTERM
killall CoreServicesUIAgent 2>/dev/null
step "open quarantined" open -n -a "$W/q/$APP"
sleep 5
step "after open quarantined" sh -c "$(declare -f running); running; pgrep -x CoreServicesUIAgent >/dev/null && echo CoreServicesUIAgent running; xattr -p com.apple.quarantine q/$APP | cut -d';' -f1,3"
stop
step "open user approved" open -n -a "$W/qa/$APP"
sleep 5
step "after open user approved" sh -c "$(declare -f running); running; xattr -p com.apple.quarantine qa/$APP | cut -d';' -f1,3"
step "lsappinfo user approved" sh -c "$(declare -f lsinfo); lsinfo"
stop
step "open plain" open -n -a "$W/u/$APP"
sleep 5
step "after open plain" sh -c "$(declare -f running); running"
step "lsappinfo plain" sh -c "$(declare -f lsinfo); lsinfo"
stop
step "log show launch" sh -c "log show --last 3m --predicate 'eventMessage CONTAINS[c] \"MacLab\" AND (process == \"launchservicesd\" OR process == \"runningboardd\")' --style compact 2>&1 | sed -E 's/^[0-9-]+ [0-9:.]+ +//; s/\\[[0-9]+:[0-9a-f]+\\]//' | cut -c1-240 | head -n 40"

# launchd's replies to runningboardd during an open (the routines a launchd stand-in must answer): only when dtrace may trace it
step "dtrace" sh -c 'sudo -n dtrace -q -n "BEGIN { exit(0); }" 2>&1 | head -n 3'
sudo -n dtrace -q -o "$W/dt.txt" -n '
mach_trap::mach_msg2_trap:entry /execname == "runningboardd"/ { self->d = arg0; this->p = (uint32_t *)copyin(arg0, 24); self->sid = this->p[5]; }
mach_trap::mach_msg2_trap:entry /execname == "runningboardd" && (self->sid & 0xff000000) == 0x40000000 && n < 40/ { n++; printf("\nsend id 0x%x size %u\n", self->sid, ((uint32_t *)copyin(arg0, 24))[1]); }
mach_trap::mach_msg2_trap:return /self->d && execname == "runningboardd" && m < 60/ { this->h = (uint32_t *)copyin(self->d, 24); }
mach_trap::mach_msg2_trap:return /self->d && execname == "runningboardd" && m < 60 && this->h[5] == 0x20000000 && this->h[1] < 2048/ { m++; printf("\nrecv id 0x%x size %u\n", this->h[5], this->h[1]); tracemem(copyin(self->d, 2048), 2048); }
mach_trap::mach_msg2_trap:return /self->d/ { self->d = 0; }' >/dev/null 2>&1 & DT=$!
sleep 8
open -n -a "$W/u/$APP"; sleep 6; stop
sudo -n kill -INT "$DT" 2>/dev/null; sleep 2; sudo -n kill -KILL "$DT" 2>/dev/null
step "dtrace runningboardd launchd routines" sh -c "test -s dt.txt && head -c 60000 dt.txt || echo 'no trace'"
