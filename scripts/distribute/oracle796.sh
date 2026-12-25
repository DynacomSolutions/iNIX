#!/bin/bash
# 10.INIX-796 Mac oracle: the committed fixture dmg (dist.py dmg --tauri-conf, Linux-built pure HFS+ UDIF with a Finder .DS_Store) read by Finder.
# Run by xctest-oracle.yml (inputs: ref, script=scripts/distribute/oracle796.sh). Results are printed between markers (no artifacts there).
#   Proof without Apple Events first: session facts, `open` of the volume, the Finder windows the window server lists (oracle796_windows.swift), screenshots (SHOT796).
#   Then, only if Automation allows it, Finder by AppleScript (`finder:` lines) and a control layout made by Finder on a read-write copy (DSREF796).
#   Read the log with scripts/distribute/oracle796_read.py. Every osascript has a 30 s alarm (exit 142) so a TCC prompt cannot hang the job.
set -u
here=$(cd "$(dirname "$0")" && pwd); img="$here/fixtures/layout796.dmg"; work=$(mktemp -d "${TMPDIR:-/tmp}/o796.XXXXXX"); vol=/Volumes/LayoutDemo
osa() { perl -e 'alarm 30; exec @ARGV' osascript "$@"; }
detach() { hdiutil detach "$vol" >/dev/null 2>&1; e1=$?; e2=none; if [ "$e1" -ne 0 ]; then hdiutil detach -force "$vol" >/dev/null 2>&1; e2=$?; fi; echo "$1 exit: $e1 (force: $e2)"; }
echo "=== ORACLE796 BEGIN"
sw_vers | sed 's/^/os: /'
echo "session: user=$(id -un)"; echo "session: manager=$(launchctl managername 2>&1)"; echo "session: console=$(stat -f %Su /dev/console 2>&1)"
echo "session: $(pgrep -lx Finder || echo "no Finder process")"; echo "session: $(pgrep -lx WindowServer || echo "no WindowServer process")"
hdiutil verify "$img" 2>&1 | sed 's/^/verify: /'; echo "verify exit: ${PIPESTATUS[0]}"
hdiutil imageinfo "$img" 2>&1 | sed 's/^/imageinfo: /'; echo "imageinfo exit: ${PIPESTATUS[0]}"
dev=$(hdiutil attach -nomount -readonly "$img" | awk '/Apple_HFS/ {print $1}')
fsck_hfs -fn "$dev" 2>&1 | sed 's/^/fsck: /'; echo "fsck exit: ${PIPESTATUS[0]}"
hdiutil detach "${dev%s*}" >/dev/null 2>&1
hdiutil attach -readonly -noautoopen "$img" >/dev/null; echo "attach exit: $?"
ls -la "$vol" 2>&1 | sed 's/^/ls: /'; ls -la "$vol/.background" 2>&1 | sed 's/^/ls: /'
echo "=== OURDS796 BEGIN"; xxd "$vol/.DS_Store"; echo "=== OURDS796 END"
shasum -a 256 "$vol/.DS_Store" "$vol/.background/dmg-background.png" 2>&1 | sed 's/^/sha: /'
open "$vol"; echo "open exit: $?"; sleep 6
if swiftc -O -o "$work/win" "$here/oracle796_windows.swift" 2>"$work/swiftc.err"; then wout=$("$work/win" 2>&1); wx=$?
else sed 's/^/swiftc: /' "$work/swiftc.err"; wout=$(swift "$here/oracle796_windows.swift" 2>&1); wx=$?; fi
printf '%s\n' "$wout"; echo "windows exit: $wx"
W=$(printf '%s\n' "$wout" | awk '/^window: / && /onscreen=true/ { id=$0; sub(/.*id=/, "", id); sub(/ .*/, "", id); b=$0; sub(/.*bounds=/, "", b); split(b, a, ",");
  if ($0 ~ /name=LayoutDemo bounds/ || (a[3] >= 640 && a[3] <= 700)) { print id; exit } }')
echo "window pick: ${W:-none}"
err=$(screencapture -x "$work/full.png" 2>&1); echo "shot full: $? $err"
if [ -n "$W" ]; then err=$(screencapture -x -o -l "$W" "$work/window.png" 2>&1); echo "shot window: $? $err"; fi
n=0; for k in full window; do if [ -s "$work/$k.png" ]; then n=$((n+1)); echo "=== SHOT796 BEGIN $k"; base64 < "$work/$k.png"; echo "=== SHOT796 END"; fi; done
[ "$n" -eq 0 ] && echo "=== SHOT796 NONE"
osa <<'AS' 2>&1 | sed 's/^/finder: /'
set AppleScript's text item delimiters to ","
tell application "Finder"
  tell disk "LayoutDemo"
    open
    delay 3
    set w to container window
    set v to icon view options of w
    log "bounds=" & (bounds of w as text)
    log "view=" & (current view of w as text)
    log "toolbar=" & (toolbar visible of w as text)
    log "statusbar=" & (statusbar visible of w as text)
    log "icon_size=" & (icon size of v as text)
    log "arrangement=" & (arrangement of v as text)
    try
      log "background=" & (name of (background picture of v as alias))
    on error
      log "background=none"
    end try
    log "app=" & (position of item "LayoutDemo.app" as text)
    log "applications=" & (position of item "Applications" as text)
  end tell
end tell
AS
fx=${PIPESTATUS[0]}; echo "finder exit: $fx"
if [ "$fx" -eq 142 ]; then echo "finder: blocked (exit 142, no Automation grant for Finder)"; else osa -e 'tell application "Finder" to close every window' >/dev/null 2>&1; fi
detach detach
# control: Finder makes the layout itself (create-dmg's AppleScript) on a read-write copy of the fixture
hdiutil convert "$img" -format UDRW -o "$work/rw.dmg" >/dev/null 2>&1; echo "convert exit: $?"
hdiutil attach -readwrite -noautoopen "$work/rw.dmg" >/dev/null; echo "attach rw exit: $?"
if [ "$fx" -eq 142 ]; then echo "control: skipped, Finder automation blocked"; else
rm -f "$vol/.DS_Store"
osa <<'AS' 2>&1 | sed 's/^/control: /'
set AppleScript's text item delimiters to ","
tell application "Finder"
  tell disk "LayoutDemo"
    open
    set current view of container window to icon view
    set toolbar visible of container window to false
    set statusbar visible of container window to false
    set the bounds of container window to {10, 60, 670, 460}
    set theViewOptions to the icon view options of container window
    set arrangement of theViewOptions to not arranged
    set icon size of theViewOptions to 128
    set text size of theViewOptions to 16
    set background picture of theViewOptions to file ".background:dmg-background.png"
    set position of item "LayoutDemo.app" of container window to {180, 190}
    set position of item "Applications" of container window to {480, 190}
    close
    open
    delay 2
    update without registering applications
    delay 2
    close
  end tell
end tell
AS
echo "control exit: ${PIPESTATUS[0]}"
sync; sleep 2
echo "=== DSREF796 BEGIN"; base64 < "$vol/.DS_Store"; echo "=== DSREF796 END"
echo "=== DSREFHEX796 BEGIN"; xxd "$vol/.DS_Store"; echo "=== DSREFHEX796 END"
fi
ls -la "$vol" 2>&1 | sed 's/^/ls rw: /'
detach "detach rw"
rm -rf "${work:?}"
echo "=== ORACLE796 END"
