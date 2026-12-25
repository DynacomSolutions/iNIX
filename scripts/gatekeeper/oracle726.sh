#!/bin/bash
# 10.INIX-726 Mac oracle: the gatekeeper.yml cells 10.INIX-697 left REFUSED, on the committed notarised dmg (docs/research/artifacts/inix-591),
# so the Linux lane (live726.py) can be compared step by step: hdiutil attach and the mounted volume, the launch from it, app translocation
# (Security's SecTranslocate entry points, probe tl726, and LaunchServices `open`), the first-launch decision, log show and enforce.sh.
# Usage: oracle726.sh DIR   (DIR holds CatalystLab-notarised.dmg, CatalystLab-adhoc-min26.dmg (Linux-built, xorriso) and tl726, the probe built on Linux from scripts/darwinuser/fixtures/tl726.c)
# Prints one "== name ==" block per step; never exits early. Changes only the ephemeral job VM.
HERE=$(cd "$(dirname "$0")" && pwd); D=$(cd "$1" && pwd); W=$(mktemp -d); cd "$W" || exit 1
step() { printf '\n== %s ==\n' "$1"; shift; "$@" 2>&1; echo "exit: $?"; }
Q="0083;$(printf '%x' "$(date +%s)");Safari;"; QA="00c3;$(printf '%x' "$(date +%s)");Safari;"
APP=IOSLab.app; EXE=Contents/MacOS/IOSLab
alive() { # NAME PID: alive after 5 s?, then SIGTERM and the exit status
  sleep 5
  if kill -0 "$2" 2>/dev/null; then echo "$1: ALIVE after 5 s"; kill -TERM "$2"; wait "$2"; echo "$1: exit after SIGTERM $?"; else wait "$2"; echo "$1: EXITED, code $?"; fi
}
tl_pid() { pgrep -f "AppTranslocation/.*/$APP/$EXE" | head -n 1; }

step host sh -c 'sw_vers; uname -m; spctl --status; id -u'
step "enforce.sh" bash "$HERE/enforce.sh"
volume() { # TAG IMAGE MNT: attach a quarantined copy of IMAGE at MNT, then the checks on the mounted volume and the launch from it
  T=$1; cp "$D/$2" "$T.dmg"
  step "$T quarantine dmg" xattr -w com.apple.quarantine "$Q" "$T.dmg"
  step "$T hdiutil attach" sh -c "hdiutil attach -nobrowse -readonly -mountpoint '$W/$3' '$T.dmg' | sed 's#$W#\$W#'"
  step "$T mount entry" sh -c "mount | grep ' on $W/$3 ' | sed 's#$W#\$W#'"
  step "$T volume listing" sh -c "cd '$3' && find . | LC_ALL=C sort | while read -r f; do stat -f '%Sp %z %N%SY' \"\$f\"; done"
  step "$T volume owners" sh -c "stat -f '%Su %Sg' '$3/$APP'; id -un"
  step "$T volume xattrs" sh -c "cd '$3' && xattr -lr . | sed 's/;[0-9a-f]\{8\};/;<time>;/' | LC_ALL=C sort | head -n 40"
  step "$T write on volume" sh -c "touch '$3/inix726' && echo allowed || echo refused"
  step "$T codesign verify app on dmg" codesign --verify --deep --strict --verbose=2 "$3/$APP"
  step "$T spctl execute app on dmg" spctl --assess --type execute -vv "$3/$APP"
  "$3/$APP/$EXE" >"$T-launch.log" 2>&1 & P=$!
  step "$T launch from dmg" alive "$T launch from dmg" "$P"
  step "$T launch from dmg output" head -c 600 "$T-launch.log"
}
volume adhoc CatalystLab-adhoc-min26.dmg amnt
step "adhoc detach" hdiutil detach "$W/amnt"
volume notarised CatalystLab-notarised.dmg mnt

# translocation without LaunchServices: the probe on a quarantined copy (as Finder leaves a download)
rm -rf q && mkdir q && ditto "mnt/$APP" "q/$APP" && xattr -w -r com.apple.quarantine "$Q" "q/$APP"
step "tl726 quarantined copy" sh -c "'$D/tl726' '$W/q/$APP' | sed 's#$W#\$W#g'"
step "tl726 copy without quarantine" sh -c "rm -rf u && mkdir u && ditto 'mnt/$APP' 'u/$APP' && '$D/tl726' '$W/u/$APP' | sed 's#$W#\$W#g'"
step "tl726 app on the read-only dmg (quarantine from the image)" sh -c "'$D/tl726' '$W/mnt/$APP' | sed 's#$W#\$W#g'"

# first launch through LaunchServices: no approval (the prompt waits for a click nobody gives), then the user-approved flag 0x40
killall CoreServicesUIAgent 2>/dev/null
rm -rf q2 && mkdir q2 && ditto "mnt/$APP" "q2/$APP" && xattr -w -r com.apple.quarantine "$Q" "q2/$APP"
step "open quarantined" open -n -a "$W/q2/$APP"
sleep 5
step "after open quarantined" sh -c "p=\$(pgrep -f 'AppTranslocation/.*/$APP/$EXE' | head -n 1); [ -n \"\$p\" ] && echo running translocated || echo not running; pgrep -fl CoreServicesUIAgent >/dev/null && echo CoreServicesUIAgent running; xattr -p com.apple.quarantine q2/$APP | cut -d';' -f1,3"
P=$(tl_pid); [ -n "$P" ] && kill -TERM "$P"; killall CoreServicesUIAgent 2>/dev/null; sleep 1
rm -rf q3 && mkdir q3 && ditto "mnt/$APP" "q3/$APP" && xattr -w -r com.apple.quarantine "$QA" "q3/$APP"
step "open quarantined (user approved)" open -n -a "$W/q3/$APP"
sleep 5
step "after open user approved" sh -c "p=\$(pgrep -f 'AppTranslocation/.*/$APP/$EXE' | head -n 1); [ -n \"\$p\" ] && { echo running translocated; ps -o command= -p \$p | sed -E 's#AppTranslocation/[0-9A-F-]+/#AppTranslocation/<UUID>/#; s#/private/var/folders/[^/]+/[^/]+/#/private/var/folders/<user>/#'; } || echo not running; xattr -p com.apple.quarantine q3/$APP | cut -d';' -f1,3"
step "lsappinfo" sh -c "lsappinfo list | grep -i -A8 'IOSLab' | grep -iE 'bundle path|executable path|pid|arch|type' | sed -E 's#AppTranslocation/[0-9A-F-]+/#AppTranslocation/<UUID>/#g' | head -n 8"
P=$(tl_pid); [ -n "$P" ] && { kill -TERM "$P"; sleep 1; kill -0 "$P" 2>/dev/null && echo "still alive" || echo "user-approved app ended on SIGTERM"; }
step "log show syspolicyd" sh -c "log show --last 3m --predicate 'process == \"syspolicyd\"' --style compact 2>&1 | grep -iE 'IOSLab|prompt|translocat|GK |evaluat|notari|scan' | sed -E 's/^[0-9-]+ [0-9:.]+ +//; s/\\[[0-9:]+\\]//g' | cut -c1-240 | tail -n 30"
step "log show launch" sh -c "log show --last 3m --predicate 'eventMessage CONTAINS[c] \"IOSLab\" AND (process == \"launchservicesd\" OR process == \"runningboardd\" OR process == \"amfid\" OR process == \"kernel\" OR process == \"syspolicyd\")' --style compact 2>&1 | grep -v CFNetwork | sed -E 's/^[0-9-]+ [0-9:.]+ +//' | cut -c1-240 | tail -n 25"
step "notarised detach" hdiutil detach "$W/mnt"
