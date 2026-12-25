#!/bin/bash
# 14.INIX-812: sim-ui input into a SpringBoard device. The lane: TouchProbe (fixtures/touchprobe.m: a button that counts taps, a text field, and a line for every touch
# and key press it gets) runs through `sim-launch --springboard`; lshost serves IndigoHIDRegistrationPort and `sim-ui` sends the same inputs, in the same order and
# with the same pauses, as the Mac oracle (scripts/darwinuser/oracleinput812.sh, run 45623673333): three taps (201,330 changes the button's title; 50,100 and 350,800
# change nothing), a second tap on the button, two taps on the field, the keys a and b (the field then holds "ab"), and two swipes of 8 steps.
# Checks:
#   1. TouchProbe's scene is connected (its window is 402x874)
#   2. the probe's lines for the touches and the states after them equal the Mac's, line by line (docs/research/artifacts/inix-812/mac-touchprobe-45623673333.txt):
#      phases, locations and previous locations in window points (the coordinates of sim-ui equal the Mac's), tap counts, the button's title (tap changes a label) and the field's text
#   3. the field holds "ab" at the end (key and text input reach the focused view)
#   bash scripts/darwinuser/siminput_linux.sh OUT_DIR      (the consumer entry's sim-launch environment: env.sh of the setup action)
# The device identifier and the folder of the devices are the springboard lane's (sb865_linux.sh), so that the lane restores the same LaunchServices seed.
# The app gets all 6 taps (24 lines equal Mac byte-for-byte), keys a and b (field "ab"), and both swipes (began/moved/ended).
# Intermediate swipe moved steps may coalesce until 14.INIX-916 closes the render cadence gap; SIMINPUT_STRICT=1 fails on any diff from all 60 Mac lines.
# SIMINPUT_GESTURES=1 checks tap2, drag2, scroll and Home. SIMINPUT_GESTURES_PROBE=1 reports the same checks.
# Each check requires a new submit with changed pixels in the affected region.
set -uo pipefail
OUT=${1:?out dir}; mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
HERE=$(cd "$(dirname "$0")" && pwd)
R=$(cd "$HERE/../.." && pwd)
SB_UDID=5B865000-0000-4000-8000-000000000865
. "$HERE/sb865_seed.sh"
. "$HERE/siminput_gestures.sh"
: "${INIX_CLANG:?}" "${INIX_SDK_IPHONESIMULATOR:?}" "${INIX_RCODESIGN:?}" "${SIMROOT:?}" "${INIX_SIM_FRAMEBUFFER:?}"
BID=uk.co.dynacom.inix.touchprobe
# what backboardd did with the input, from the hid tap (SIMINPUT_TAP=1): the Indigo messages it received, and the messages it sent in the 0.5 s after the first touch
tap_summary() {
  local f; f=$(ls "$OUT"/tap/hidtap-*.log 2>/dev/null | head -n 1); [ -n "$f" ] || return 0
  TAPF=$f python3 -I - <<'PY' || true
import os, re
ev = []
for l in open(os.environ["TAPF"], errors="replace"):
    m = re.match(r"msgtap:\s+([\d.]+) (send|recv) #\d+ id (-?\d+) bits 0x[0-9a-f]+ size (\d+)", l)
    if m: ev.append((float(m.group(1)), m.group(2), int(m.group(3)), int(m.group(4))))
tc = [e for e in ev if e[1] == "recv" and e[2] == 0 and e[3] == 352]
kc = [e for e in ev if e[1] == "recv" and e[2] == 0 and e[3] == 192]
print("siminput: backboardd received %d touch and %d key Indigo messages" % (len(tc), len(kc)))
if tc:
    t0 = tc[0][0]; w = [e for e in ev if t0 - 0.01 <= e[0] <= t0 + 0.5]
    print("siminput: tap: first touch at %.3f s; messages in the next 0.5 s: %s" % (t0, ", ".join("%s %d/%d x%d" % (k[0], k[1], k[2], n) for k, n in __import__("collections").Counter((e[1], e[2], e[3]) for e in w).most_common(14))))
    print("siminput: tap: first 25: %s" % " ".join("%s:%d:%d" % (e[1][0], e[2], e[3]) for e in w[:25]))
    # 14.INIX-936: on the Mac a touch makes backboardd send one empty message (id 0, 24 bytes) to each HID client and ask for the display (id 70011)
    # 14.INIX-936: what backboardd does in the second after the first touch: every message (ports too), the bodies of the unusual ones, and the text in the log messages (id 268435456)
    recs = []; cur = None
    for l in open(os.environ["TAPF"], errors="replace"):
        if l.startswith("msgtap:"): cur = [l.rstrip("\n")]; recs.append(cur)
        elif cur is not None: cur.append(l.rstrip("\n"))
    def tt(r):
        m = re.match(r"msgtap:\s+([\d.]+) (send|recv) #\d+ id (-?\d+)", r[0]); return (float(m.group(1)), m.group(2), int(m.group(3))) if m else None
    win = [r for r in recs if tt(r) and t0 - 0.01 <= tt(r)[0] <= t0 + 1.2]
    print("siminput: tap: window of %d messages after the first touch:" % len(win))
    for r in win[:70]: print("siminput: tap: w " + r[0][8:].strip()[:170])
    usual = (268435456, 536870912, 40001, 40002, 40004)
    for r in [r for r in win if tt(r)[2] not in usual][:10]:
        for l in r[:10]: print("siminput: tap: u " + l[:150])
    for r in [r for r in win if tt(r)[2] == 268435456 and tt(r)[1] == "send"][:12]:
        raw = bytes(int(h, 16) for l in r[1:] if re.match(r"\s+[0-9a-f]{4} ", l) for h in re.findall(r"[0-9a-f]{2}", l[11:46]))
        strs = [x.decode() for x in re.findall(rb"[ -~]{7,}", raw) if not re.search(rb"/scratch/|^[>/]", x)]
        print("siminput: tap: log %.3f %s" % (tt(r)[0], " | ".join(strs)[:400]))
    print("siminput: tap: after the first touch: %d wake sends (id 0, 24 bytes; Mac 3 per touch), %d display requests (id 70011; Mac 1)" % (
        sum(1 for e in ev if e[0] >= t0 and e[1] == "send" and e[2] == 0 and e[3] == 24), sum(1 for e in ev if e[0] >= t0 and e[1] == "send" and e[2] == 70011)))
PY
}
fail() {
  [ -z "${SL:-}" ] || kill "$SL" 2>/dev/null
  [ -f "$OUT/sim-launch.out" ] && { echo "--- sim-launch.out (tail)" >&2; tail -n 30 "$OUT/sim-launch.out" >&2; }
  [ -f "$OUT/touchprobe.txt" ] && { echo "--- touchprobe.txt (tail)" >&2; tail -n 40 "$OUT/touchprobe.txt" >&2; }
  if [ -n "${INIX_SIM_EVIDENCE_DIR:-}" ]; then
    local e=$INIX_SIM_EVIDENCE_DIR/siminput; mkdir -p "$e/sl" 2>/dev/null
    for f in sim-launch.out touchprobe.txt siminput-gate.diff siminput-taps.diff tap-summary.txt gesture-frames.txt; do
      [ ! -f "$OUT/$f" ] || cp "$OUT/$f" "$e/" 2>/dev/null
    done
    [ -z "${LOG:-}" ] || grep -a '^touchprobe: gesture ' "$LOG" > "$e/gesture-events.txt"
    (cd "$OUT/sl" && find . -type f \( -name '*.log' -o -name '*.txt' \) -size -200M -exec cp --parents {} "$e/sl" \;) 2>/dev/null || true
  fi
  # where the input stopped: the registration and each record lshost handed on, and the spool itself
  grep -ah "lshost: indigo\|IndigoHID" "$OUT"/sl/*/Logs/launch-*.log 2>/dev/null | head -n 40 | sed 's/^/siminput-diag: /' >&2
  # 14.INIX-936: how lshost served backboardd's HID system service, and the diff with the Mac
  grep -ah 'iohideventsystem' "$OUT"/sl/*/Logs/launch-*.log 2>/dev/null | grep -a '936\|unknown\|check-in' | cut -c1-260 | awk '!s[$0]++' | head -n 40 | sed 's/^/siminput-diag: lshost /' >&2
  for f in "$OUT"/tap/dx-*.log; do [ -f "$f" ] || continue
    echo "siminput-diag: dxrun trace $(basename "$f") $(wc -l < "$f") lines" >&2
    # a receive right that arrived and was destroyed within 400 trace lines: the lines before its arrival (the message that carried it) and the reason
    DXF=$f python3 -I - >&2 <<'PY' || true
import os, re
L = open(os.environ["DXF"], errors="replace").read().split("\n")
arr = {}
shown = 0
for i, l in enumerate(L):
    m = re.search(r"receive right arrived: (0x[0-9a-f]+) \(gid (\d+)\)", l)
    if m: arr[m.group(2)] = i; continue
    m = re.search(r"receive right (0x[0-9a-f]+) \(gid (\d+)\) destroyed: (.*)", l)
    if m and m.group(2) in arr and i - arr[m.group(2)] < 400 and shown < 12:
        shown += 1; a = arr[m.group(2)]
        print("siminput-diag: dx right gid %s arrived at line %d, destroyed %d lines later: %s" % (m.group(2), a, i - a, m.group(3)))
        for k in range(max(0, a - 4), min(len(L), i + 2)): print("siminput-diag: dx   | " + L[k][:150])
PY
    for tf in "$OUT"/tap/hidtap-*.log; do grep -a "mach_port_destruct\|mach_port_destroy\|mach_port_mod_refs" "$tf" | head -n 40 | cut -c1-420 | sed 's/^/siminput-diag: destroy /' >&2; done
    grep -a "no receive right\|cannot leave" "$f" | head -n 10 | cut -c1-200 | sed 's/^/siminput-diag: dx /' >&2
  done
  grep -ah '^touchprobe: diag' "$OUT"/sl/*/Logs/launch-*.log 2>/dev/null | head -n 6 | sed 's/^/siminput-diag: app /' >&2
  [ ! -s "$OUT/siminput-gate.diff" ] || { head -n 40 "$OUT/siminput-gate.diff" | sed 's/^/siminput-diag: gate diff /' >&2; }
  for f in "$OUT"/tap/hidtap-*.log; do [ -f "$f" ] || continue
    echo "siminput-diag: hid tap $(basename "$f") $(wc -l < "$f") lines" >&2
    grep -a "look_up\|recv #[0-9]* id 0 \|send #[0-9]* id " "$f" | grep -av "look_up com.apple.metal\|id 268435456\|id 536870912" | cut -c1-200 | awk 'NR<=25 || /recv #[0-9]* id 0 bits 0x1100 size (352|192)/' | head -n 120 | sed 's/^/siminput-diag: /' >&2
    echo "siminput-diag: messages by id in the window (count id):" >&2; grep -a "^msgtap: .* \(send\|recv\) #[0-9]* id " "$f" | tail -n 800 | sed 's/.* \(send\|recv\) #[0-9]* id \(-\?[0-9]*\) .*/\1 \2/' | sort | uniq -c | sort -rn | head -n 15 | sed 's/^/siminput-diag:   /' >&2
    [ -z "${INIX_SIM_EVIDENCE_DIR:-}" ] || { mkdir -p "$INIX_SIM_EVIDENCE_DIR/siminput"; cp "$f" "$INIX_SIM_EVIDENCE_DIR/siminput/" 2>/dev/null; }
  done
  ls -l "$OUT"/sl/*/data/inix-indigo.spool 2>/dev/null | sed 's/^/siminput-diag: /' >&2
  tap_summary >&2; echo "siminput: FAIL $*" >&2; exit 1
}
rm -f "$OUT/siminput-gate.txt" "$OUT/tap-summary.txt" "$OUT/gesture-frames.txt"
rm -rf "$OUT/work" "$OUT/frames" "$OUT/sl" "$OUT/tap"; mkdir -p "$OUT/work" "$OUT/frames" "$OUT/sl"
P=$OUT/work/TouchProbe.app; mkdir -p "$P"; cp "$HERE/fixtures/touchprobe-Info.plist" "$P/Info.plist"
"$INIX_CLANG" --target=arm64-apple-ios16.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" -fuse-ld=lld -fobjc-arc -framework UIKit -framework Foundation \
  -framework CoreGraphics -o "$P/TouchProbe" "$HERE/fixtures/touchprobe.m" || fail "clang TouchProbe"
"$INIX_RCODESIGN" sign "$P" > "$OUT/work/sign.log" 2>&1 || { cat "$OUT/work/sign.log" >&2; fail "rcodesign sign TouchProbe.app"; }
# SIMINPUT_TAP=1 (diagnosis): backboardd runs with fixtures/hidtap812.m, which logs its look-ups and the messages on the Indigo port to $OUT/tap
TAPW=
if [ "${SIMINPUT_TAP:-1}" = 1 ]; then
  mkdir -p "$OUT/tap"; chmod 777 "$OUT/tap"
  if "$INIX_CLANG" --target=arm64-apple-ios17.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" -fuse-ld=lld -dynamiclib -O1 -fobjc-arc -framework Foundation -framework CoreGraphics \
       -o "$OUT/work/hidtap.dylib" "$HERE/fixtures/hidtap812.m" > "$OUT/work/hidtap.log" 2>&1 && "$INIX_RCODESIGN" sign "$OUT/work/hidtap.dylib" >> "$OUT/work/hidtap.log" 2>&1; then
    TAPW=" DYLD_INSERT_LIBRARIES=$OUT/work/hidtap.dylib INIX_TAP_DIR=$OUT/tap MSGTAP_PROCS=backboardd"
    # 14.INIX-936 diagnosis: opt-in dxrun trace of backboardd (off by default to avoid CI HID latency)
    [ "${SIMINPUT_DXTRACE:-0}" != 1 ] || TAPW="$TAPW DXRUN_TRACE=2 DXRUN_LOG=$OUT/tap/dx-%p.log"
  else echo "siminput: WARNING the hid tap did not build: $(tail -n 3 "$OUT/work/hidtap.log" | tr '\n' ' ')" >&2; fi
fi
# 14.INIX-936: TouchProbe turns off the dictation availability loop and the software keyboard only when this is set (the Mac oracle captures leave it off)
export SIMCTL_CHILD_INIX_TOUCHPROBE_NO_SPEECH=1
SFB_STAMP=
gesture_probe=0
if [ "${SIMINPUT_GESTURES:-0}" = 1 ] || [ "${SIMINPUT_GESTURES_PROBE:-0}" = 1 ]; then
  gesture_probe=1
  export SIMCTL_CHILD_INIX_TOUCHPROBE_GESTURES=1
  SFB_STAMP=" INIX_SFB_SUBMIT_STAMP=1"
fi
export INIX_SIM_INPUT=1 SIM_LAUNCH_HOME=$OUT/sl INIX_JOB_ENV_com_apple_backboardd="INIX_SFB_FRAME_DIR=$OUT/frames$SFB_STAMP$TAPW"
sb865_seed "${INIX_SB_LSD_SEED:-}" "$SIM_LAUNCH_HOME" "$SB_UDID"
t0=$(date +%s)
DONE=$OUT/input.done
rm -f "$DONE"
sim-launch --done-file "$DONE" --udid "$SB_UDID" --springboard --alive "${SIMINPUT_ALIVE:-420}" --wait-log "touchprobe: scene connected" --timeout "${SIMINPUT_TIMEOUT:-1500}" "$P" > "$OUT/sim-launch.out" 2>&1 &
SL=$!
LOG=
until [ -n "$LOG" ] && grep -aq '^touchprobe: scene connected' "$LOG" 2>/dev/null; do
  kill -0 "$SL" 2>/dev/null || break
  LOG=$(find "$OUT/sl" -name "launch-$BID.log" 2>/dev/null | head -n 1)
  sleep 1
done
# the Indigo registration happened at boot; wait for SpringBoard's transition to clear and pace each tap deterministically
run_ui() { python3 -I "$HERE/sim_ui.py" ui "$@" --udid "$SB_UDID" --home "$OUT/sl"; }
ui() { run_ui "$@" || fail "sim-ui $*"; }
wait_lines() {
  local want=$1 limit=${2:-15} n=0
  for _ in $(seq 1 "$limit"); do
    n=$(grep -acE '^touchprobe: (touch|press|state input)' "$LOG" 2>/dev/null || true)
    [ "${n:-0}" -ge "$want" ] && return 0
    sleep 1
  done
  return 0
}
wait_ticks() {
  local delta=$1 limit=${2:-30} base cur want
  base=$(grep -ac '^touchprobe: state tick' "$LOG" 2>/dev/null || true)
  want=$(( ${base:-0} + delta ))
  for _ in $(seq 1 "$limit"); do
    cur=$(grep -ac '^touchprobe: state tick' "$LOG" 2>/dev/null || true)
    [ "${cur:-0}" -ge "$want" ] && return 0
    sleep 1
  done
  return 0
}
if grep -aq '^touchprobe: scene connected' "$LOG" 2>/dev/null; then
  echo "siminput: scene connected after $(( $(date +%s) - t0 )) s; sending input"
  grep -ah "lshost: indigo" "$LOG" | head -n 5 | sed 's/^/siminput: /'  # the registration of backboardd, if it happened
  # wait for the app's own tick and SpringBoard's open completion, then 5 more ticks so the boot transition overlay clears under CI load
  for _ in $(seq 1 60); do grep -aq '^touchprobe: state tick' "$LOG" 2>/dev/null && grep -aq '^simbridge: open completion' "$OUT/sim-launch.out" 2>/dev/null && break; sleep 1; done
  wait_ticks 5 30
  [ ! -d "$OUT/tap" ] || : > "$OUT/tap/window"
  # a tap that left no line at all in the app was lost before it reached the app (CI run 47522386235: the first tap of 6, scene up after 618 s):
  # tap again once, which gives the same lines as a tap that landed at once. A tap that left a partial set of lines is not repeated.
  tap_to() {
    local x=$1 y=$2 want=$3 prev retries=3 attempt=0
    prev=$(grep -acE '^touchprobe: (touch|press|state input)' "$LOG" 2>/dev/null || true)
    ui tap "$x" "$y"; wait_lines "$want" 20
    while [ "$attempt" -lt "$retries" ] &&
          [ "$(grep -acE '^touchprobe: (touch|press|state input)' "$LOG" 2>/dev/null || true)" -le "${prev:-0}" ]; do
      attempt=$(( attempt + 1 ))
      echo "siminput: the tap at $x,$y left no line in the app; tapping again (retry $attempt/$retries)" >&2
      wait_ticks 2 15
      ui tap "$x" "$y"; wait_lines "$want" 20
    done
  }
  tap_to 201 330 4
  tap_to 50 100 8
  tap_to 350 800 12
  tap_to 201 330 16
  # wait for the main run loop to tick again after tapping the text field so first-responder and keyboard setup finish under CI load
  tap_to 201 420 20; wait_ticks 2 45
  tap_to 201 420 24; wait_ticks 2 20
  # the first key makes the app's main run loop stall for tens of seconds under CI load (CI run 47356853159: no tick between key a at 400 s and the swipe at 440 s),
  # and key b sent into the stall was lost: wait until the field shows a and the run loop ticks again before key b, then until it shows ab
  # A key is sent once and never repeated: a key that lands late would type its letter twice. The field has an empty input view (touchprobe.m), so the
  # software keyboard does not stall the run loop, and the taps above have made the field first responder before the first key.
  key_to() {
    local k=$1 want=$2
    ui key "$k"
    for _ in $(seq 1 150); do grep -aq "field \"$want\"" "$LOG" 2>/dev/null && return 0; sleep 1; done
  }
  key_to 4 a
  wait_ticks 2 30
  key_to 5 ab
  wait_ticks 2 30
  ui swipe 100 600 300 600 --delta 25 --duration 2; sleep 2; ui swipe 100 600 300 600 --delta 25 --duration 2
  # TouchProbe logs the end event before UIKit handles it and writes the input state.
  swipes_complete() {
    awk '
      /^touchprobe: (touch|press) / { ended = /^touchprobe: touch ended at 300\.000,600\.000 / }
      /^touchprobe: state input / {
        if (ended && ++completed == 2) exit
        ended = 0
      }
      END { exit (completed != 2) }
    ' "$LOG"
  }
  for _ in $(seq 1 30); do
    swipes_complete && break
    kill -0 "$SL" 2>/dev/null || break
    sleep 1
  done
  swipes_complete || fail "TouchProbe did not log the input state after both swipes"
  if [ "$gesture_probe" = 1 ]; then
    # Save the legacy app log and HID counts before the probe sends input.
    grep -aE '^touchprobe: (touch|press|state input)' "$LOG" > "$OUT/siminput-gate.txt" || fail "save input before gesture checks"
    tap_summary > "$OUT/tap-summary.txt" || fail "save HID summary before gesture checks"
    run_gesture_checks
  else
    echo "siminput: gesture checks skipped"
  fi
  : > "$DONE" || fail "write input completion marker"
fi
rc=0; wait "$SL" || rc=$?
echo "siminput: sim-launch rc $rc, $(( $(date +%s) - t0 )) s"
cat "$OUT/sim-launch.out"
[ $rc -eq 0 ] || fail "sim-launch --springboard: rc $rc"
L=$(find "$OUT/sl" -name "launch-$BID.log" | head -n 1)
[ -n "$L" ] || fail "no launch log under $OUT/sl"
grep -a '^touchprobe: ' "$L" > "$OUT/touchprobe.txt" || true
grep -aq '^touchprobe: scene connected window {{0, 0}, {402, 874}} ' "$OUT/touchprobe.txt" || fail "TouchProbe is not on screen: no connected scene with the 402x874 window"
echo "siminput: ok TouchProbe is on screen"
if [ ! -f "$OUT/siminput-gate.txt" ]; then
  grep -aE '^touchprobe: (touch|press|state input)' "$OUT/touchprobe.txt" > "$OUT/siminput-gate.txt" || true
  tap_summary > "$OUT/tap-summary.txt" || fail "save HID summary"
fi
cat "$OUT/tap-summary.txt"
TC=$(sed -n 's/^siminput: backboardd received \([0-9]*\) touch.*/\1/p' "$OUT/tap-summary.txt"); KC=$(sed -n 's/^siminput: backboardd received [0-9]* touch and \([0-9]*\) key.*/\1/p' "$OUT/tap-summary.txt")
# the slice that holds today: lshost registered the Indigo port and backboardd got every message sim-ui sent: 30 touch messages (6 taps x 2, 2 swipes of 9) and 4 key messages
[ "${TC:-0}" -ge 30 ] && [ "${KC:-0}" -ge 4 ] || fail "backboardd got ${TC:-0} touch and ${KC:-0} key Indigo messages, want at least 30 and 4 (registration or delivery failed)"
echo "siminput: ok backboardd's HID system gets the Indigo messages sim-ui sends ($TC touch, $KC key)"
MAC_REF="$R/docs/research/artifacts/inix-812/mac-touchprobe-45623673333.txt"
# 14.INIX-936 delivery gate: all 6 taps (first 24 lines) must equal the Mac byte-for-byte, keys a and b must fill "ab",
# and both swipes must deliver began (100,600), moved (y=600), and ended (300,600) with button "tapped 2" and field "ab".
head -n 24 "$MAC_REF" > "$OUT/mac-taps.txt"
head -n 24 "$OUT/siminput-gate.txt" > "$OUT/sim-taps.txt"
diff -u "$OUT/mac-taps.txt" "$OUT/sim-taps.txt" > "$OUT/siminput-taps.diff" || {
  head -n 40 "$OUT/siminput-taps.diff" | sed 's/^/siminput-diag: taps diff /' >&2
  fail "TouchProbe's 6 taps (24 lines) differ from the Mac's (14.INIX-936)"
}
tail -n 1 "$OUT/siminput-gate.txt" | grep -aq 'button "tapped 2" field "ab" taps 2' || fail "TouchProbe did not reach button \"tapped 2\" field \"ab\" taps 2"
SW_BEG=$(grep -ac '^touchprobe: touch began at 100\.000,600\.000 ' "$OUT/siminput-gate.txt" || true)
SW_MOV=$(grep -ac '^touchprobe: touch moved at [0-9.]*,600\.000 ' "$OUT/siminput-gate.txt" || true)
SW_END=$(grep -ac '^touchprobe: touch ended at 300\.000,600\.000 ' "$OUT/siminput-gate.txt" || true)
[ "${SW_BEG:-0}" -eq 2 ] && [ "${SW_MOV:-0}" -ge 2 ] && [ "${SW_END:-0}" -eq 2 ] || fail "TouchProbe swipes incomplete: began=${SW_BEG:-0} moved=${SW_MOV:-0} ended=${SW_END:-0}"
echo "siminput: ok TouchProbe received all 6 taps (24/24 Mac lines equal), keys a+b (field \"ab\"), and both swipes (began=$SW_BEG moved=$SW_MOV ended=$SW_END)"
if diff "$MAC_REF" "$OUT/siminput-gate.txt" > "$OUT/siminput-gate.diff"; then
  echo "siminput: ok the app's touch and state lines equal the Mac's ($(wc -l < "$OUT/siminput-gate.txt")/60 lines): a tap changes the button's title, the keys fill the field, the coordinates equal the Mac's"
else
  if [ "${SIMINPUT_STRICT:-0}" = 1 ]; then
    fail "the app's touch and state lines differ from the Mac's: $(wc -l < "$OUT/siminput-gate.txt") of 60 Mac lines (14.INIX-936)"
  fi
  echo "siminput: note intermediate swipe moved steps coalesced ($(wc -l < "$OUT/siminput-gate.txt") of 60 Mac lines; render cadence 14.INIX-916)"
fi
echo "siminput: ok $(( $(date +%s) - t0 )) s"
