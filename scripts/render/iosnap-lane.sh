#!/bin/bash
# 14.INIX-920 (render plan R4): the `simctl io screenshot` lane. `sim-launch --springboard --io-screenshots` runs ScreenProbe (the fixed test pattern of
# fixtures/screenprobe.m) under SpringBoard with the Dynamic Island ON (the device starts without SBSuppressDynamicIslandCompletely). `simctl.py io booted
# screenshot` then writes the key live through the CoreSimulatorBridge stand-in and cfprefsd, reads the next frame and clears the key, as the Mac's bridge does
# (R3 58s, Mac run 44156243387). Checks, with imgcmp.py (99% of the pixels within 8/255) against the Mac's `simctl io screenshot` of the same app
# (docs/research/artifacts/inix-865/mac-sim-44071759665.png):
#   1. the screenshot has no Dynamic Island: it equals the Mac's;
#   2. the frame before it (the island is on) differs from the Mac's in the island's rows only (the top 200 pixel rows), so the key had an effect;
#   3. after the clear the island is back: a second screenshot's "before" frame has the island again, and the second screenshot equals the Mac's.
# Same device identifier and folders as scripts/darwinuser/sb865_linux.sh, so that the LaunchServices seed of the springboard lane fits (sb865_seed.sh).
# Needs the consumer environment (env.sh of .github/actions/setup). Usage: iosnap-lane.sh OUT_DIR. Exit 0 when all checks pass.
set -uo pipefail
OUT=${1:?out dir}; mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
HERE=$(cd "$(dirname "$0")" && pwd); R=$(cd "$HERE/../.." && pwd); DU=$R/scripts/darwinuser
SB_UDID=5B865000-0000-4000-8000-000000000865
MAC=$R/docs/research/artifacts/inix-865/mac-sim-44071759665.png
: "${INIX_CLANG:?}" "${INIX_SDK_IPHONESIMULATOR:?}" "${INIX_RCODESIGN:?}" "${SIMROOT:?}" "${INIX_SIM_FRAMEBUFFER:?}" "${INIX_SIM_LAUNCH:?}"
. "$DU/sb865_seed.sh"
fail() { evidence; grep -a '^sim-launch: \|^Traceback\|^[A-Za-z]*Error: ' "$OUT/sim-launch.out" 2>/dev/null | tail -n 8 >&2; echo "iosnap: FAIL $*" >&2; kill_launch; exit 1; }
# the device is ended the way a normal run ends it: CTL/done ends the alive window and sim-launch stops the device itself; TERM only when it does not in 90 s
kill_launch() {
  [ -z "${LP:-}" ] && return 0
  touch "$IOCTL/done" 2>/dev/null
  timeout 90 tail --pid="$LP" -f /dev/null 2>/dev/null
  kill -0 "$LP" 2>/dev/null && kill -TERM "$LP" 2>/dev/null
  wait "$LP" 2>/dev/null; LP=
}
# sim-launch keeps evidence only when it fails itself: after a screenshot failure the lane keeps the device's text logs and its own logs for the CI upload (INIX_SIM_EVIDENCE_DIR)
evidence() {
  local e=${INIX_SIM_EVIDENCE_DIR:-}; [ -n "$e" ] || return 0
  e=$e/iosnap; mkdir -p "$e" 2>/dev/null || return 0
  cp "$OUT"/sim-launch.out "$OUT"/shot*.log "$OUT"/imgcmp*.txt "$OUT"/*-cmp.txt "$OUT"/*-masked.txt "$e"/ 2>/dev/null
  find "$OUT/sl" -path '*/Logs/*.log' -size -20M -exec cp {} "$e"/ \; 2>/dev/null
  return 0
}
rm -rf "$OUT/work" "$OUT/sl" "$OUT"/*.png; mkdir -p "$OUT/work" "$OUT/sl"
P=$OUT/work/ScreenProbe.app; mkdir -p "$P"; cp "$DU/fixtures/screenprobe-Info.plist" "$P/Info.plist"
"$INIX_CLANG" --target=arm64-apple-ios16.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" -fuse-ld=lld -fobjc-arc -framework UIKit -framework Foundation \
  -framework CoreGraphics -o "$P/ScreenProbe" "$DU/fixtures/screenprobe.m" || fail "clang ScreenProbe"
"$INIX_RCODESIGN" sign "$P" > "$OUT/work/sign.log" 2>&1 || { cat "$OUT/work/sign.log" >&2; fail "rcodesign sign ScreenProbe.app"; }
export SIM_LAUNCH_HOME=$OUT/sl
sb865_seed "${INIX_SB_LSD_SEED:-}" "$SIM_LAUNCH_HOME" "$SB_UDID"
IOCTL=$SIM_LAUNCH_HOME/$SB_UDID/Logs/ctl
python3 -I "$DU/sb865_evict.py" "${INIX_HOME:-$SIMROOT}" & ep=$!
timeout "${SB865_EVICT_WAIT:-180}" tail --pid=$ep -f /dev/null 2>/dev/null || echo "iosnap: page cache evict still running: the lane goes on"
t0=$(date +%s)
# the device runs until this lane creates CTL/done (or --alive ends); the screenshots are taken in that window
"$INIX_SIM_LAUNCH" --udid "$SB_UDID" --springboard --io-screenshots --alive "${IOSNAP_ALIVE:-1200}" --timeout "${IOSNAP_TIMEOUT:-1500}" "$P" > "$OUT/sim-launch.out" 2>&1 &
LP=$!
STATE=$SIM_LAUNCH_HOME/$SB_UDID/sim-launch.json
end=$(( $(date +%s) + ${IOSNAP_BOOT_WAIT:-900} ))
until grep -q '^io-screenshots: ' "$OUT/sim-launch.out" 2>/dev/null; do
  kill -0 "$LP" 2>/dev/null || fail "sim-launch ended before the app was open (see $OUT/sim-launch.out)"
  [ "$(date +%s)" -lt "$end" ] || fail "the app was not open in ${IOSNAP_BOOT_WAIT:-900} s"
  sleep 2
done
echo "iosnap: the app is open $(( $(date +%s) - t0 )) s after the launch"
# the app's scene is connected (ScreenProbe prints a line in the device's launch log): before that the device is still starting jobs, and a preference write waits for them
end=$(( $(date +%s) + ${IOSNAP_SCENE_WAIT:-600} ))
until grep -aqs 'screenprobe: connect scene' "$SIM_LAUNCH_HOME/$SB_UDID"/Logs/launch-*.log; do
  kill -0 "$LP" 2>/dev/null || fail "sim-launch ended before the app's scene connected"
  [ "$(date +%s)" -lt "$end" ] || fail "the app's scene did not connect in ${IOSNAP_SCENE_WAIT:-600} s"
  sleep 2
done
echo "iosnap: the app's scene is connected $(( $(date +%s) - t0 )) s after the launch"; sleep 20
SC="python3 -I $DU/simctl.py"
cmp() { python3 -I "$DU/imgcmp.py" "$@"; }
# A screenshot, then its checks. The scene may not be on screen yet in the first seconds: a screenshot that differs is repeated (bounded).
shoot() {  # shoot N: writes shotN.png and preN.png. The frames are exact (numbered frame files), so a try fails only when SpringBoard was too slow to react: then it is tried again.
  local n=$1 i
  for i in 1 2 3; do
    if ! python3 -I "$DU/iosnap.py" screenshot "$SIM_LAUNCH_HOME" "$SB_UDID" "$OUT/shot$n.png" --before "$OUT/pre$n.png" > "$OUT/shot$n.log" 2>&1; then
      echo "iosnap: screenshot $n try $i: $(tail -n 1 "$OUT/shot$n.log" | cut -c1-250)"; cat "$OUT/shot$n.log" >> "$OUT/shot$n.all.log"; sleep 20; continue
    fi
    if cmp "$OUT/shot$n.png" "$MAC" --diff "$OUT/diff$n.png" > "$OUT/imgcmp$n.txt" 2>&1; then return 0; fi
    echo "iosnap: screenshot $n try $i differs from the Mac's: $(tail -n 1 "$OUT/imgcmp$n.txt" | cut -c1-200)"; sleep 5
  done
  return 1
}
shoot 1 || fail "the first screenshot never equals the Mac's (see $OUT/imgcmp1.txt, $OUT/diff1.png)"
echo "iosnap: 1 $(tail -n 1 "$OUT/imgcmp1.txt")"
# 2. the frame before the key was set has the island: it differs from the Mac's, and only in the top rows
cmp "$OUT/pre1.png" "$MAC" > "$OUT/pre1-cmp.txt" && fail "the frame before the first screenshot equals the Mac's: the island was not on (see $OUT/pre1-cmp.txt)"
cmp "$OUT/pre1.png" "$MAC" --mask-top 200 > "$OUT/pre1-masked.txt" || fail "the frame before the first screenshot differs from the Mac's below the island's rows ($(tail -n 1 "$OUT/pre1-masked.txt" | cut -c1-200))"
echo "iosnap: 2 the frame with the island differs only in the top 200 rows: $(tail -n 1 "$OUT/pre1-cmp.txt" | cut -c1-200)"
# 3. after the clear the island is back (the "before" frame of a second screenshot), and the second screenshot equals the Mac's again
shoot 2 || fail "the second screenshot never equals the Mac's (see $OUT/imgcmp2.txt, $OUT/diff2.png)"
cmp "$OUT/pre2.png" "$MAC" > "$OUT/pre2-cmp.txt" && fail "the frame after the clear equals the Mac's: the island did not come back (see $OUT/pre2-cmp.txt)"
cmp "$OUT/pre2.png" "$MAC" --mask-top 200 > "$OUT/pre2-masked.txt" || fail "the frame after the clear differs from the Mac's below the island's rows ($(tail -n 1 "$OUT/pre2-masked.txt" | cut -c1-200))"
echo "iosnap: 3 the island is back after the clear, and screenshot 2 equals the Mac's: $(tail -n 1 "$OUT/imgcmp2.txt")"
# the same through simctl.py io (the command a consumer runs)
$SC io booted screenshot "$OUT/viasimctl.png" 2> "$OUT/simctl.err" || { cat "$OUT/simctl.err" >&2; fail "simctl.py io booted screenshot"; }
grep -q '^Wrote screenshot to: ' "$OUT/simctl.err" || fail "simctl.py io printed no 'Wrote screenshot to:' line"
cmp "$OUT/viasimctl.png" "$MAC" > "$OUT/viasimctl-cmp.txt" || fail "simctl.py io screenshot differs from the Mac's ($(tail -n 1 "$OUT/viasimctl-cmp.txt" | cut -c1-200))"
echo "iosnap: simctl io booted screenshot: $(tail -n 1 "$OUT/viasimctl-cmp.txt")"
touch "$IOCTL/done"; wait "$LP" 2>/dev/null; LP=
echo "iosnap: ok the screenshot has no island as the Mac's, the island is on before and back after ($(( $(date +%s) - t0 )) s)"
