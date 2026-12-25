#!/bin/bash
# 8.INIX-270 / 271: run Apple's own tools on a Linux-built, Developer ID signed, notarised and stapled macOS app, zip and dmg.
# Usage: vm_check.sh DIR   (DIR holds MacLab.app.tgz, MacLab.zip, MacLab.dmg). Prints one "== name ==" block per step; never exits early.
# 8.INIX-297: INIX_ENFORCE=1 first tries to switch Gatekeeper assessments on for this (ephemeral) VM, see enforce.sh; the quarantined launch uses `open` as Finder does.
HERE=$(cd "$(dirname "$0")" && pwd); D=$(cd "$1" && pwd); W=$(mktemp -d); cd "$W" || exit 1
step() { printf '\n== %s ==\n' "$1"; shift; "$@" 2>&1; echo "exit: $?"; }
Q="0083;$(printf '%x' "$(date +%s)");Safari;"   # as a browser download would set it

[ "${INIX_ENFORCE:-}" = 1 ] && step "enforce gatekeeper" bash "$HERE/enforce.sh"
step host sh -c 'sw_vers; uname -m; xcodebuild -version; spctl --status'
mkdir app && tar -xzf "$D/MacLab.app.tgz" -C app && A=$W/app/MacLab.app
step "ticket present" ls -l "$A/Contents/CodeResources"
step "codesign verify app" codesign --verify --deep --strict --verbose=2 "$A"
step "codesign display app" codesign -dvv "$A"
step "stapler validate app" xcrun stapler validate -v "$A"
step "quarantine app" xattr -w -r com.apple.quarantine "$Q" "$A"
step "spctl execute app (quarantined)" spctl --assess --type execute -vv "$A"

step "main binary build version" sh -c "otool -l '$A/Contents/MacOS/MacLab' | grep -A5 LC_BUILD_VERSION | head -14"
mkdir zip && ditto -x -k "$D/MacLab.zip" zip && step "ditto zip unpack" ls zip
step "spctl execute zip app (quarantined, no staple)" sh -c "xattr -w -r com.apple.quarantine '$Q' zip/MacLab.app; spctl --assess --type execute -vv zip/MacLab.app"

cp "$D/MacLab.dmg" . && step "quarantine dmg" xattr -w com.apple.quarantine "$Q" MacLab.dmg
step "spctl open dmg" spctl --assess --type open --context context:primary-signature -vv MacLab.dmg
step "stapler validate dmg" xcrun stapler validate -v MacLab.dmg
step "hdiutil verify" hdiutil verify MacLab.dmg
step "hdiutil attach" hdiutil attach -nobrowse -readonly -mountpoint "$W/mnt" MacLab.dmg
step "mounted" ls -l "$W/mnt"
step "codesign verify app on dmg" codesign --verify --deep --strict --verbose=2 "$W/mnt/MacLab.app"
"$W/mnt/MacLab.app/Contents/MacOS/MacLab" >"$W/launch.log" 2>&1 & P=$!
sleep 3
if kill -0 "$P" 2>/dev/null; then echo "launch from dmg: ALIVE after 3 s"; else wait "$P"; echo "launch from dmg: EXITED, code $?"; fi
head -c 600 "$W/launch.log"
kill "$P" 2>/dev/null
# a copy with the quarantine flag, launched through LaunchServices (which runs it from a randomised AppTranslocation path) (the path Gatekeeper assesses), alive after 3 s
rm -rf "$W/q" && mkdir "$W/q" && ditto "$W/mnt/MacLab.app" "$W/q/MacLab.app" && xattr -w -r com.apple.quarantine "$Q" "$W/q/MacLab.app"
step "spctl execute copy from dmg (quarantined)" spctl --assess --type execute -vv "$W/q/MacLab.app"
step "open quarantined app" open -n -a "$W/q/MacLab.app"
sleep 3
if pgrep -f "AppTranslocation/.*/MacLab.app/Contents/MacOS/MacLab" >/dev/null; then echo "quarantined launch via open: ALIVE after 3 s"; else echo "quarantined launch via open: NOT RUNNING"; fi
pkill -f "AppTranslocation/.*/MacLab.app/Contents/MacOS/MacLab" 2>/dev/null
# the first-launch prompt ("downloaded from the Internet") needs a click nobody gives in a CI VM; flag 0x40 is the bit Finder sets once the user has approved it
killall CoreServicesUIAgent 2>/dev/null
rm -rf "$W/q2" && mkdir "$W/q2" && ditto "$W/mnt/MacLab.app" "$W/q2/MacLab.app" && xattr -w -r com.apple.quarantine "00c3;$(printf '%x' "$(date +%s)");Safari;" "$W/q2/MacLab.app"
step "open quarantined app (user approved)" open -n -a "$W/q2/MacLab.app"
sleep 3
if pgrep -f "AppTranslocation/.*/MacLab.app/Contents/MacOS/MacLab" >/dev/null; then echo "user-approved quarantined launch via open: ALIVE after 3 s"; else echo "user-approved quarantined launch via open: NOT RUNNING"; fi
pkill -f "AppTranslocation/.*/MacLab.app/Contents/MacOS/MacLab" 2>/dev/null
# the same prompt answered through System Events (needs the accessibility permission; the error is printed when it is missing)
rm -rf "$W/q3" && mkdir "$W/q3" && ditto "$W/mnt/MacLab.app" "$W/q3/MacLab.app" && xattr -w -r com.apple.quarantine "$Q" "$W/q3/MacLab.app"
open -n -a "$W/q3/MacLab.app"; sleep 2
step "answer the first-launch prompt" osascript -e 'tell application "System Events" to tell process "CoreServicesUIAgent" to click (first button of window 1 whose name is "Open")'
sleep 3
if pgrep -f "AppTranslocation/.*/MacLab.app/Contents/MacOS/MacLab" >/dev/null; then echo "quarantined launch via open, prompt answered: ALIVE after 3 s"; else echo "quarantined launch via open, prompt answered: NOT RUNNING"; fi
step "processes after the prompt" sh -c "ps -axo pid,etime,comm | grep -i '[M]acLab'; lsappinfo list | grep -i -A3 maclab | head -n 12; ls -t ~/Library/Logs/DiagnosticReports 2>/dev/null | head -n 3"
step "log show launch" sh -c "log show --last 1m --predicate 'eventMessage CONTAINS[c] \"MacLab\" AND (process == \"launchservicesd\" OR process == \"runningboardd\" OR process == \"amfid\" OR process == \"kernel\" OR process == \"MacLab\" OR process == \"syspolicyd\")' --style compact 2>&1 | grep -v CFNetwork | tail -n 25 | cut -c1-260"
pkill -f "AppTranslocation/.*/MacLab.app/Contents/MacOS/MacLab" 2>/dev/null
# a quarantined executable started from a shell (no LaunchServices prompt)
rm -rf "$W/q4" && mkdir "$W/q4" && ditto "$W/mnt/MacLab.app" "$W/q4/MacLab.app" && xattr -w -r com.apple.quarantine "$Q" "$W/q4/MacLab.app"
"$W/q4/MacLab.app/Contents/MacOS/MacLab" >"$W/q4.log" 2>&1 & P4=$!
sleep 3
if kill -0 "$P4" 2>/dev/null; then echo "quarantined executable from a shell: ALIVE after 3 s"; else wait "$P4"; echo "quarantined executable from a shell: EXITED, code $?"; fi
head -c 300 "$W/q4.log"; kill "$P4" 2>/dev/null
step "log show gatekeeper" sh -c "log show --last 2m --predicate 'process == \"syspolicyd\" OR process == \"CoreServicesUIAgent\"' --style compact 2>&1 | tail -n 25"
# contrast: the same app signed with the same Developer ID but never notarised (no ticket) with the quarantine flag must be rejected when assessments are enabled
if [ -f "$D/MacLab-unnotarised.app.tgz" ]; then
  mkdir unnot && tar -xzf "$D/MacLab-unnotarised.app.tgz" -C unnot && xattr -w -r com.apple.quarantine "$Q" unnot/MacLab.app
  step "spctl execute Developer ID signed, not notarised app (quarantined)" spctl --assess --type execute -vv unnot/MacLab.app
fi
step "detach" hdiutil detach "$W/mnt"
