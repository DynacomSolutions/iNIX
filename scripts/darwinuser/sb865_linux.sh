#!/bin/bash
# 14.INIX-865: sim-launch --springboard boots SpringBoard and opens the app through it. The lane: ScreenProbe (fixtures/screenprobe.m, which draws a
# fixed test pattern) runs through `sim-launch --springboard` (waiting for `screenprobe: t60 rbs ` and `screenprobe: ax end `, then `--alive 60`); backboardd's SimFramebuffer stand-in keeps every frame (INIX_SFB_FRAME_DIR).
# Five checks (the fifth, 14.INIX-916, is the frame count at the end; report only until its fix lands):
#   1. the app's own lines in the launch log: its scene connected with one key window of the iPhone 17 Pro's 402x874 points
#   1b. (14.INIX-809 A1) the scene, window, screen and RunningBoard lines equal the Mac's, line by line: the scene is foregroundActive (state 0) at
#      `active`, the key window frame and safe area, UIScreen bounds, scale and nativeBounds, and the app's task state with the visibility endowment
#      (docs/research/artifacts/inix-809/mac-screenprobe-44785027809.txt, Mac oracle run 44785027809)
#   1c. (14.INIX-809 A2) the app's accessibility tree (the five probe controls, public and runtime passes) equals the Mac's
#      (docs/research/artifacts/inix-809/mac-ax-44787733024.txt, Mac oracle run 44787733024). ScreenProbe is built with -DSCREENPROBE_AX: it adds the controls,
#      dumps the tree and removes the controls again, so that the last frame is the fixed test pattern
#   1d. (14.INIX-811) sim-ui ui describe-all prints the idb-shaped element list for that tree (docs/research/artifacts/inix-922/idb-describe-all-screenprobe.json, a real Mac `idb ui describe-all`, 14.INIX-922)
#   2. the screenshot of `sim-launch --screenshot` (14.INIX-810: the last frame, 1206x2622 PNG) equals the Mac's `simctl io screenshot` of the same app (docs/research/artifacts/inix-865/mac-sim-44071759665.png,
#      Mac oracle run 44071759665): the images have the same size and at least 99% of the pixels are within 8/255 (imgcmp.py)
# Prints the run time and the peak memory of the lane's cgroup (the CI runner's fit).
#   bash scripts/darwinuser/sb865_linux.sh OUT_DIR      (the consumer entry's sim-launch environment: env.sh of the setup action)
# Exit status 0: both checks pass.
# 13.INIX-905: the device identifier and the folder of the devices are fixed, so that the cold and the seeded boot differ only by the seed
# (INIX_SB_LSD_SEED, the LaunchServices database of sb865_seed.sh). The line `springboard boot: seeded KEY` or `springboard boot: cold (REASON)` says which ran.
# SB865_ALIVE and SB865_STOP_AFTER_LAUNCH exist for the recipe that makes the seed (scripts/ci/sb-lsd-seed-inputs.sh); the lane sets neither.
set -uo pipefail
OUT=${1:?out dir}; mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
HERE=$(cd "$(dirname "$0")" && pwd)
R=$(cd "$HERE/../.." && pwd)
SB_UDID=5B865000-0000-4000-8000-000000000865
ALIVE=${SB865_ALIVE:-60}
. "$HERE/sb865_seed.sh"
: "${INIX_CLANG:?}" "${INIX_SDK_IPHONESIMULATOR:?}" "${INIX_RCODESIGN:?}" "${SIMROOT:?}" "${INIX_SIM_FRAMEBUFFER:?}"
# On a failure after the launch, the lane log gets a bounded block of evidence (sb865_diag.py); it never changes the exit status.
diag() {  # diag quiet: keep the evidence files, print no block (the first launch of 14.INIX-939's second try)
  [ -f "$OUT/sim-launch.out" ] || return 0
  local l; l=$(find "$OUT/sl" -name 'launch-uk.co.dynacom.inix.screenprobe.log' 2>/dev/null | head -n 1)
  [ "${1:-}" = quiet ] || timeout 60 python3 -I "$HERE/sb865_diag.py" "$l" "$OUT/sim-launch.out" "${INIX_SIM_EVIDENCE_DIR:-}" >&2 || true
  # 10.INIX-908: sim-launch keeps evidence only when it fails itself; a scene or frame failure has rc 0, so the lane keeps the device's text
  # logs (every launch log, runningboardd's and SpringBoard's lines among them), sim-launch.out and screenprobe.txt for the CI upload
  [ -n "${INIX_SIM_EVIDENCE_DIR:-}" ] || return 0
  local e=$INIX_SIM_EVIDENCE_DIR/sb865; mkdir -p "$e/sl" || return 0
  cp "$OUT/sim-launch.out" "$e/sim-launch.log" 2>/dev/null || true
  [ -f "$OUT/screenprobe.txt" ] && cp "$OUT/screenprobe.txt" "$e/" 2>/dev/null
  local f
  for f in ax-translator-reply.json describe-all-translator.json describe-all-translator.diff; do
    [ ! -f "$OUT/$f" ] || cp "$OUT/$f" "$e/" 2>/dev/null
  done
  [ -f "$OUT/pidsuspend.txt" ] && cp "$OUT/pidsuspend.txt" "$e/" 2>/dev/null
  (cd "$OUT/sl" && find . -type f \( -name '*.log' -o -name '*.txt' -o -name '*.plist' \) -size -200M -exec cp --parents {} "$e/sl" \;) 2>/dev/null || true
  echo "sb865-diag: evidence kept in $e ($(find "$e" -type f | wc -l) files)" >&2
}
# 14.INIX-810: sim-launch's own error lines (its stderr is in sim-launch.out) go last, where the CI log's tail shows them
fail() { diag; grep -a '^sim-launch: \|^Traceback\|^[A-Za-z]*Error: ' "$OUT/sim-launch.out" 2>/dev/null | tail -n 8 >&2; echo "sb865: FAIL $*" >&2; exit 1; }
# 14.INIX-925: a failed line gate explains itself in the lane log. The block holds the diff ('<' is the Mac's line, '>' this run's) and the first lines the app
# printed, with their line numbers in screenprobe.txt, so that the order of the timer lines (tN) and the scene lines (connect, active) shows. check.sh prints
# every "sb865-gate: " line before the tail of the lane log, which the long diag block would push out.
gate_report() {  # $1 name of the gate, $2 the diff file
  { echo "$1 differs, '<' is the Mac's line, '>' is this run's:"; head -n 60 "$2"
    echo "the first 80 lines of screenprobe.txt (line number: text):"; grep -a '' "$OUT/screenprobe.txt" | head -n 80 | cut -c1-200 | cat -n | sed 's/^ *//'
  } | sed 's/^/sb865-gate: /' >&2
}
rm -rf "$OUT/work" "$OUT/frames" "$OUT/sl"; mkdir -p "$OUT/work" "$OUT/sl"
P=$OUT/work/ScreenProbe.app; mkdir -p "$P"; cp "$HERE/fixtures/screenprobe-Info.plist" "$P/Info.plist"
"$INIX_CLANG" --target=arm64-apple-ios16.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" -fuse-ld=lld -fobjc-arc -DSCREENPROBE_AX -framework UIKit -framework Foundation \
  -framework CoreGraphics -o "$P/ScreenProbe" "$HERE/fixtures/screenprobe.m" || fail "clang ScreenProbe"
"$INIX_RCODESIGN" sign "$P" > "$OUT/work/sign.log" 2>&1 || { cat "$OUT/work/sign.log" >&2; fail "rcodesign sign ScreenProbe.app"; }
cg() { local c; c=$(sed -n 's/^0:://p' /proc/self/cgroup); cat "/sys/fs/cgroup$c/$1" 2>/dev/null || echo "unknown"; }
# where cg reads from, printed so that a CI log shows it (a pod without its own cgroup scope has no readable file: the value is then "unknown")
cgsrc() { local c; c=$(sed -n 's/^0:://p' /proc/self/cgroup); echo "/sys/fs/cgroup$c/$1"; }
# 14.INIX-810: sim-launch --screenshot keeps the last frame backboardd's SimFramebuffer stand-in got from SpringBoard and the app, as `simctl io screenshot`
export SIM_LAUNCH_HOME=$OUT/sl
sb865_seed "${INIX_SB_LSD_SEED:-}" "$SIM_LAUNCH_HOME" "$SB_UDID"
# 10.INIX-908: the cgroup's memory and CPU state, so that a failure shows if the lane was short of memory (page cache, dirty pages) or CPU time
cgstat() {
  echo "sb865: $1 memory.stat $(grep -E '^(anon|file|file_dirty|file_writeback|active_file|inactive_file) ' "$(cgsrc memory.stat)" 2>/dev/null | tr '\n' ' ')memory.current $(cg memory.current)"
  echo "sb865: $1 cpu.stat $(grep -E '^(usage_usec|nr_periods|nr_throttled|throttled_usec) ' "$(cgsrc cpu.stat)" 2>/dev/null | tr '\n' ' ')cpu.max $(cg cpu.max)"
}
# 10.INIX-908: the setup step's roots fill the pod's memory limit with page cache (CI memory.peak 24 GiB, the lane needs about 3 GiB). Drop the cache
# of $INIX_HOME before the launch (sb865_evict.py starts the writeback of dirty pages and drops the clean ones), so that the kernel does not reclaim it
# while SpringBoard opens the app. No sync: syncfs waits in state D for the whole file system and no timeout can stop it. The lane waits for the
# evict for SB865_EVICT_WAIT seconds at most, then goes on (more of the cache then stays in place).
cgstat before-evict
ts=$(date +%s%N)
python3 -I "$HERE/sb865_evict.py" "${INIX_HOME:-$SIMROOT}" & ep=$!
timeout "${SB865_EVICT_WAIT:-180}" tail --pid=$ep -f /dev/null 2>/dev/null \
  || echo "sb865: page cache evict still running after ${SB865_EVICT_WAIT:-180} s: the lane goes on"
echo "sb865: page cache evict waited $(( ($(date +%s%N) - ts) / 1000000 )) ms"
cgstat before-launch
# Phase times for the CI log (13.INIX-905, 14.INIX-869): sb865_phases.py watches the device's launch logs and sim-launch.out once a second and notes when each marker first
# shows, as monotonic seconds since the launch: the jobs (lsd, installd, SpringBoard, the bridge), the bridge's lookup, install and open (start and end of each),
# the app and its scene. At the scene it adds the cgroup's memory split. It also records backboardd job starts for the frame cadence gate.
PH=$OUT/phases.txt; : > "$PH"; rm -f "$OUT/.launched"
# 14.INIX-916 (diagnosis, SB865_FRAMETAP=1): backboardd runs with fixtures/frametap809.c, which logs what arms Core Animation's frame timer (mk_timer arms,
# the render block's posts, with backtraces and counts per 5 s) to $OUT/tap.
# SimFramebuffer also records the time spent staging each surface and publishing it.
if [ "${SB865_FRAMETAP:-0}" = 1 ]; then
  mkdir -p "$OUT/tap"; chmod 777 "$OUT/tap"
  rm -f "$OUT/tap/simfb.log"
  export INIX_JOB_ENV_com_apple_backboardd="${INIX_JOB_ENV_com_apple_backboardd:-} INIX_SFB_TRACE_CAPTURE=1 INIX_SFB_LOG=$OUT/tap/simfb.log"
  if "$INIX_CLANG" --target=arm64-apple-ios17.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" -fuse-ld=lld -dynamiclib -O1 -framework CoreFoundation \
       -o "$OUT/work/frametap.dylib" "$HERE/fixtures/frametap809.c" > "$OUT/work/frametap.log" 2>&1 && "$INIX_RCODESIGN" sign "$OUT/work/frametap.dylib" >> "$OUT/work/frametap.log" 2>&1; then
    INIX_JOB_ENV_com_apple_backboardd+=" DYLD_INSERT_LIBRARIES=$OUT/work/frametap.dylib INIX_TAP_DIR=$OUT/tap INIX_TAP_PROCS=backboardd"
  else echo "sb865: WARNING the frame tap did not build: $(tail -n 3 "$OUT/work/frametap.log" | tr '\n' ' ')" >&2; fi
fi
# 14.INIX-914: dxrun logs each pid_suspend and pid_resume (the lines `dxrun: pid_suspend(PID) -> errno E, count C`) into the processes' logs, without the system call trace
export DXRUN_TRACE_PIDSUSPEND=${DXRUN_TRACE_PIDSUSPEND:-1}
# 14.INIX-939: under load runningboardd can start the app twice, as two jobs a few seconds apart (run 45635880632), and stop the first one. The device log then
# holds the lines of both runs, which no gate below can tell apart, so sim-launch ends with 75 and the lane launches a fresh device once more.
# Attempts with another result, a failure included, count as they are. The first launch's evidence stays in sb865-attempt1 of the evidence folder.
# The screenshot reference has no accessibility controls. Keep the live probe
# opt-in because waiting for its reply delays removal of the controls.
AXR="$OUT/sl/$SB_UDID/Logs/ctl/ax.dump.done"
ax_args=()
wait_args=()
unset SIMCTL_CHILD_INIX_SCREENPROBE_AX_REQUEST
if [ -z "${SB865_STOP_AFTER_LAUNCH:-}" ]; then
  # Wait deterministically for the t60 RunningBoard sample and the AX dump before the settle window so axwait() (max 30 s), axremove() and backboardd redraw finish before the screenshot.
  wait_args=(--wait-log "screenprobe: t60 rbs " --wait-log "screenprobe: ax end ")
  if [ -n "${SB865_AX_AFTER:-}" ]; then
    ax_args=(--ax-translator "$SB865_AX_AFTER")
  elif [ "${SB865_AX_PROBE:-0}" = 1 ] || [ "${SB865_AX_ENFORCE:-0}" = 1 ]; then
    ax_args=(--ax-translator 0)
    export SIMCTL_CHILD_INIX_SCREENPROBE_AX_REQUEST="${AXR%.done}"
  fi
fi
attempt=1
cadence_env=${INIX_JOB_ENV_com_apple_backboardd:-}
while :; do
  if [ "${SB865_CADENCE:-0}" = 1 ]; then
    cadence_dir=$OUT/work/cadence-$attempt
    mkdir -p "$cadence_dir"
    export INIX_JOB_ENV_com_apple_backboardd="$cadence_env INIX_SB_CADENCE_DIR=$cadence_dir"
  fi
  T0MONO=$(python3 -I -c 'import time; print("%.3f" % time.clock_gettime(time.CLOCK_MONOTONIC))'); t0=$(date +%s); rc=0
  python3 -I "$HERE/sb865_phases.py" watch "$OUT" "$PH" "$T0MONO" & PW=$!
  sim-launch --udid "$SB_UDID" --springboard "${ax_args[@]}" "${wait_args[@]}" --alive "$ALIVE" --screenshot "$OUT/last.png" --timeout "${SB865_TIMEOUT:-1500}" "$P" > "$OUT/sim-launch.out" 2>&1 || rc=$?
  t1=$(date +%s)
  : > "$OUT/.launched"; wait "$PW" 2>/dev/null || true
  echo "sb865: sim-launch rc $rc, $((t1 - t0)) s; cgroup memory.peak $(cg memory.peak) bytes (read from $(cgsrc memory.peak))"
  echo "sb865: phases (seconds since the launch): $(grep -vE '^(memory|cpu) ' "$PH" | tr '\n' ',' | sed 's/,$//; s/,/, /g'); $(grep '^memory' "$PH" | head -n 1)"
  python3 -I "$HERE/sb865_phases.py" summary "$PH"
  # 14.INIX-869: the small log excerpt of the install and open phases (installd, lsd, bridge and app lines only) for the CI upload, kept on a pass as well as a failure
  [ -z "${INIX_SB_PHASE_DIR:-}" ] || python3 -I "$HERE/sb865_phases.py" excerpt "$OUT" "$INIX_SB_PHASE_DIR" || echo "sb865: WARNING the phase log excerpt was not written" >&2
  if [ "${SB865_CADENCE:-0}" = 1 ]; then
    summary=$OUT/cadence-attempt$attempt.txt
    python3 -I "$HERE/sb865_phases.py" cadence "$cadence_dir" "$PH" "$T0MONO" > "$summary" \
      || echo "sb865-cadence: WARNING the summary could not be read" > "$summary"
    if [ -n "${INIX_SB_PHASE_DIR:-}" ]; then
      mkdir -p "$INIX_SB_PHASE_DIR" && cp "$summary" "$INIX_SB_PHASE_DIR/" \
        || echo "sb865-cadence: WARNING the summary was not retained" >&2
    else
      cat "$summary"
    fi
  fi
  cgstat after-launch
  cat "$OUT/sim-launch.out"
  [ $rc -eq 75 ] && [ $attempt -lt 2 ] || break
  echo "sb865: the app was started twice in launch $attempt ($(grep -a '^sim-launch: .* started twice' "$OUT/sim-launch.out" | head -n 1 | cut -c1-200)): launching a fresh device once more"
  diag quiet
  [ -z "${INIX_SIM_EVIDENCE_DIR:-}" ] || { rm -rf "${INIX_SIM_EVIDENCE_DIR:?}/sb865-attempt$attempt"; mv "$INIX_SIM_EVIDENCE_DIR/sb865" "$INIX_SIM_EVIDENCE_DIR/sb865-attempt$attempt" 2>/dev/null || true; }
  attempt=$((attempt + 1))
  rm -rf "$OUT/sl" "$OUT/frames"; mkdir -p "$OUT/sl"
  sb865_seed "${INIX_SB_LSD_SEED:-}" "$SIM_LAUNCH_HOME" "$SB_UDID"
  : > "$PH"; rm -f "$OUT/.launched"
done
if [ "${SB865_FRAMETAP:-0}" = 1 ]; then
  for f in "$OUT"/tap/frametap-*.log; do [ -f "$f" ] || continue
    echo "sb865: frametap $(basename "$f"): $(wc -l < "$f") lines; the windows of 5 s (arms and render block posts per window):"
    grep -a 'window to' "$f" | cut -c1-600 | sed 's/^/sb865-frametap: /'
    [ -z "${INIX_SIM_EVIDENCE_DIR:-}" ] || { mkdir -p "$INIX_SIM_EVIDENCE_DIR/sb865" && cp "$f" "$INIX_SIM_EVIDENCE_DIR/sb865/" 2>/dev/null; }
  done
  if [ -f "$OUT/tap/simfb.log" ]; then
    awk '/ capture submit / {
      count++; if ($6 > lock) lock = $6; if ($9 > publish) publish = $9
      if ($16 == "stage" && $17 > stage) stage = $17
    } END {
      if (count) printf "sb865: %d capture attempts, longest lock wait %.3f ms, longest staging %.3f ms, longest publish %.3f ms\n", count, lock, stage, publish
    }' "$OUT/tap/simfb.log"
    [ -z "${INIX_SIM_EVIDENCE_DIR:-}" ] || { mkdir -p "$INIX_SIM_EVIDENCE_DIR/sb865" && cp "$OUT/tap/simfb.log" "$INIX_SIM_EVIDENCE_DIR/sb865/"; }
  fi
fi
[ $rc -eq 0 ] && grep -q '^uk\.co\.dynacom\.inix\.screenprobe: [0-9][0-9]*$' "$OUT/sim-launch.out" && grep -q "^alive after $ALIVE s\$" "$OUT/sim-launch.out" \
  && grep -q '^terminated$' "$OUT/sim-launch.out" || fail "sim-launch --springboard: rc $rc, want 0, the app opened, alive after $ALIVE s, terminated"
[ -z "${SB865_STOP_AFTER_LAUNCH:-}" ] || { echo "sb865: the launch part passed, the frame checks are left out (SB865_STOP_AFTER_LAUNCH)"; exit 0; }
# 0. (14.INIX-914) dxrun's pid_suspend works in this lane (SpringBoard runs: the app holds a FrontBoard assertion). The Mac shows the app running all the time (taskState 4 in
#    every rbs line of check 1b). So the app itself must not stay held by pid_suspend (background system apps such as PosterBoard, WidgetRenderer-Default or InputUI may be
#    suspended by runningboardd when idle and are reported for visibility). Each file is one caller's log (the lines carry no time): the script pairs inside one file and compares
#    the counts of all files.
APP_PID=$(sed -n 's/^uk\.co\.dynacom\.inix\.screenprobe: \([0-9][0-9]*\)$/\1/p' "$OUT/sim-launch.out" | head -n 1)
mapfile -d '' PSLOGS < <(find "$OUT/sl" -name '*.log' -print0 2>/dev/null)
python3 -I "$HERE/sb865_pidsuspend.py" --pid "$APP_PID" "$OUT/sim-launch.out" "${PSLOGS[@]}" | tee "$OUT/pidsuspend.txt"
[ "${PIPESTATUS[0]}" -eq 0 ] || fail "the app stays held by pid_suspend (see $OUT/pidsuspend.txt)"
# 1. the app's own output is in the device's launch log (runningboardd starts it, so it is not on this command's stdout)
L=$(find "$OUT/sl" -name 'launch-uk.co.dynacom.inix.screenprobe.log' | head -n 1)
[ -n "$L" ] || fail "no launch log under $OUT/sl"
grep -a '^screenprobe: ' "$L" > "$OUT/screenprobe.txt" || true
grep -aq '^screenprobe: connect scene UIWindowScene state -\?[0-9]* windows 1 frame {{0, 0}, {402, 874}} key 1' "$OUT/screenprobe.txt" \
  || { tail -n 20 "$OUT/screenprobe.txt" >&2; fail "ScreenProbe is not on screen: no scene with one key window of 402x874 points in $OUT/screenprobe.txt"; }
echo "sb865: ok ScreenProbe is on screen: $(grep -a '^screenprobe: connect scene' "$OUT/screenprobe.txt" | head -n 1 | cut -c1-140)"
# 1b. the Mac's own lines for the scene, windows, screen and RunningBoard (launch, connect, active, t10 to t30), in the same order
MACSP=$R/docs/research/artifacts/inix-809/mac-screenprobe-44785027809.txt
grep -aE '^screenprobe: (launch|connect|active|t[0-9]+) (cadisplay bounds|bounds |scene |rbs )' "$OUT/screenprobe.txt" | head -n "$(wc -l < "$MACSP")" > "$OUT/screenprobe-gate.txt"
diff "$MACSP" "$OUT/screenprobe-gate.txt" > "$OUT/screenprobe-gate.diff" \
  || { gate_report "the scene, window, screen and RunningBoard gate" "$OUT/screenprobe-gate.diff"; fail "the scene, window, screen or RunningBoard lines differ from the Mac's (see $OUT/screenprobe-gate.diff)"; }
grep -aq '^screenprobe: active scene UIWindowScene state 0 windows 1 ' "$OUT/screenprobe-gate.txt" || fail "the scene is not foregroundActive (state 0) at active"
echo "sb865: ok the scene is foregroundActive; key window, safe area, UIScreen and RunningBoard lines equal the Mac's ($(wc -l < "$OUT/screenprobe-gate.txt") lines)"
# 1c. the accessibility tree, line by line against the Mac's
grep -a '^screenprobe: ax ' "$OUT/screenprobe.txt" > "$OUT/screenprobe-ax.txt" || true
diff "$R/docs/research/artifacts/inix-809/mac-ax-44787733024.txt" "$OUT/screenprobe-ax.txt" > "$OUT/screenprobe-ax.diff" \
  || { gate_report "the accessibility tree gate" "$OUT/screenprobe-ax.diff"; fail "the accessibility tree differs from the Mac's (see $OUT/screenprobe-ax.diff)"; }
echo "sb865: ok the accessibility tree equals the Mac's ($(wc -l < "$OUT/screenprobe-ax.txt") lines)"
# 1d. (14.INIX-811, 14.INIX-922) `sim-ui ui describe-all` (scripts/darwinuser/sim_ui.py) reads the same dump from the device's launch log and prints idb's JSON for it; it
#    equals the real Mac `idb ui describe-all --json` of ScreenProbe (docs/research/artifacts/inix-922/, Mac run 45634775103), compared as idb's outputs are
#    (`sim-ui compare --any-pid`: traits unordered, any pid: the Mac run is another process). The app's name comes from its Info.plist in the device. Three points of `ui describe-point` are checked
#    the same way, and a point outside every element fails with exit 1 as idb's does.
A922="$R/docs/research/artifacts/inix-922"
python3 -I "$HERE/sim_ui.py" ui describe-all --home "$OUT/sl" --udid "$SB_UDID" --json > "$OUT/describe-all.json" 2> "$OUT/describe-all.err" \
  || { cat "$OUT/describe-all.err" >&2; fail "sim-ui ui describe-all failed"; }
python3 -I "$HERE/sim_ui.py" compare --any-pid "$OUT/describe-all.json" "$A922/idb-describe-all-screenprobe.json" \
  || fail "sim-ui ui describe-all differs from the real Mac idb's list (see $OUT/describe-all.json)"
python3 -I "$HERE/sim_ui.py" ui describe-all --home "$OUT/sl" --udid "$SB_UDID" --json --nested > "$OUT/describe-all-nested.json" \
  && python3 -I "$HERE/sim_ui.py" compare --any-pid "$OUT/describe-all-nested.json" "$A922/idb-describe-all-nested-screenprobe.json" \
  || fail "sim-ui ui describe-all --nested differs from the real Mac idb's (see $OUT/describe-all-nested.json)"
for P in "30 130" "60 180" "100 265"; do
  python3 -I "$HERE/sim_ui.py" ui describe-point $P --home "$OUT/sl" --udid "$SB_UDID" --json > "$OUT/describe-point.json" 2> "$OUT/describe-point.err" \
    || { cat "$OUT/describe-point.err" >&2; fail "sim-ui ui describe-point $P failed"; }
  python3 -I -c 'import json,sys; json.dump(json.load(open(sys.argv[1]))[sys.argv[2]], open(sys.argv[3], "w"))' "$A922/idb-describe-point-screenprobe.json" "$P" "$OUT/describe-point-want.json"
  python3 -I "$HERE/sim_ui.py" compare --any-pid "$OUT/describe-point.json" "$OUT/describe-point-want.json" || fail "sim-ui ui describe-point $P differs from the real Mac idb's"
done
if python3 -I "$HERE/sim_ui.py" ui describe-point 300 600 --home "$OUT/sl" --udid "$SB_UDID" --json > /dev/null 2> "$OUT/describe-point.err"; then fail "sim-ui ui describe-point 300 600 gave an element; idb fails there"; fi
grep -q "No translation object returned for simulator" "$OUT/describe-point.err" || fail "sim-ui ui describe-point 300 600 did not fail with idb's message"
echo "sb865: ok sim-ui ui describe-all (flat and --nested) and describe-point equal the real Mac idb's ($(python3 -I -c 'import json,sys; print(len(json.load(open(sys.argv[1]))))' "$OUT/describe-all.json") elements)"
# 1e. ScreenProbe keeps its controls until the bridge publishes a reply. The bridge reads the live tree.
ax_check() {
  if [ ! -s "$AXR" ]; then
    echo "no translator reply at $AXR" >&2
    return 1
  fi
  cp "$AXR" "$OUT/ax-translator-reply.json" &&
  python3 -I "$HERE/sim_ui.py" ui describe-all --translator "$OUT/ax-translator-reply.json" --expect-pid "$APP_PID" --json > "$OUT/describe-all-translator.json" &&
    python3 -I "$HERE/sim_ui.py" compare --any-pid "$OUT/describe-all-translator.json" "$A922/idb-describe-all-screenprobe.json"
}
if [ "${#ax_args[@]}" -gt 0 ]; then
  if ax_check > "$OUT/describe-all-translator.diff" 2>&1; then
    echo "sb865: ok sim-ui ui describe-all from the translator reply equals the real Mac idb's list"
  else
    echo "sb865: INFO 14.INIX-923 check 1e: $(head -c 450 "$OUT/describe-all-translator.diff" | tr '\n' ' ')"
    if [ "${SB865_AX_ENFORCE:-0}" = 1 ]; then
      fail "check 1e: live translator reply differs from the Mac reference or is missing"
    fi
  fi
fi
# 2. the last frame against the Mac's screenshot
grep -q "^screenshot $OUT/last.png 1206x2622\$" "$OUT/sim-launch.out" && [ -s "$OUT/last.png" ] || fail "sim-launch --screenshot wrote no 1206x2622 PNG (see $OUT/sim-launch.out)"
echo "sb865: sim-launch --screenshot: $(grep -a '^screenshot ' "$OUT/sim-launch.out")"
python3 -I "$HERE/imgcmp.py" "$OUT/last.png" "$R/docs/research/artifacts/inix-865/mac-sim-44071759665.png" --diff "$OUT/diff.png" | tee "$OUT/imgcmp.txt"
[ "${PIPESTATUS[0]}" -eq 0 ] || fail "the last frame differs from the Mac's screenshot (see $OUT/imgcmp.txt, $OUT/diff.png)"
echo "sb865: ok the last frame equals the Mac's screenshot (99% within 8/255); $((t1 - t0)) s, memory.peak $(cg memory.peak)"
# 3. (14.INIX-916) the frame cadence: backboardd's stand-in counts every SwapSubmit (sfbcount-<pid>.txt, and the time of each in sfbtimes-<pid>.txt, in the device's
#    frames folder). REPORT ONLY for now (owner decision, PR 1091: no fix yet, main must stay green): below the gate (SB865_MIN_SUBMITS, default in sb865_frames.py)
#    the lane prints a DEVIATION line and goes on. SB865_FRAMES_ENFORCE=1 makes it fail. The count is split per window (boot, app launch) next to the Mac's.
PBOOT=$(sed -n 's/^app //p' "$PH" | head -n 1); PSCENE=$(sed -n 's/^scene //p' "$PH" | head -n 1)
python3 -I "$HERE/sb865_frames.py" --t0 "$T0MONO" --phases "$PH" ${PBOOT:+--boot "$PBOOT"} ${PSCENE:+--scene "$PSCENE"} "$OUT/sl" | tee "$OUT/frames.txt"
[ "${PIPESTATUS[0]}" -eq 0 ] || fail "backboardd frame count: enforced gate failed, or no count file (see $OUT/frames.txt)"
echo "sb865: ok frame count step done ($(sed -n 's/^sb865: frames submitted //p' "$OUT/frames.txt" | head -n 1 | cut -c1-120); report only unless SB865_FRAMES_ENFORCE=1)"
