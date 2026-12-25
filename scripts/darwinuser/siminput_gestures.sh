#!/bin/bash
# Live gesture checks for the siminput lane. Each check runs in its own
# subshell so a mismatch does not stop the other checks.

gesture_fail() { echo "siminput: gesture check failed: $*" >&2; exit 1; }
gesture_ui() { run_ui "$@" || gesture_fail "sim-ui $*"; }

gesture_frame() {
  local name=$1 frame frame_time
  shift
  frame=$(python3 -I "$HERE/siminput_frames.py" "$OUT/frames" "$@") || gesture_fail "$name: no matching frame in the target region"
  read -r frame_time frame_hash <<< "$frame"
  printf '%s %s %s\n' "$name" "$frame_time" "$frame_hash" >> "$OUT/gesture-frames.txt" || gesture_fail "write frame evidence"
  printf 'siminput: gesture frame %s %s %s\n' "$name" "$frame_time" "$frame_hash"
}
wait_gesture() {
  local start=$1 pattern=$2 event
  for _ in $(seq 1 30); do
    event=$(tail -n "+$start" "$LOG" | grep -aE "$pattern" | tail -n 1)
    if [ -n "$event" ]; then printf '%s\n' "$event"; return 0; fi
    kill -0 "$SL" 2>/dev/null || break
    sleep 1
  done
  return 1
}
wait_scroll_change() {
  local start=$1 before_y=$2 event
  for _ in $(seq 1 30); do
    event=$(tail -n "+$start" "$LOG" | awk -v before="$before_y" '
      /^touchprobe: gesture scroll 0\.000,-?[0-9]+\.[0-9]+ [1-9][0-9]*$/ {
        split($4, offset, ",")
        if (offset[2] + 0 != before + 0) { print; exit }
      }')
    if [ -n "$event" ]; then printf '%s\n' "$event"; return 0; fi
    kill -0 "$SL" 2>/dev/null || break
    sleep 1
  done
  return 1
}
gesture_two() {
  local name=$1 start ended frame_hash
  shift
  gesture_frame "before-$name" --region "${label_region[@]}"
  start=$(( $(wc -l < "$LOG") + 1 ))
  gesture_ui "$name" "$@"
  ended=$(wait_gesture "$start" '^touchprobe: gesture two ended [1-9][0-9]*$') || gesture_fail "$name: no end event"
  wait_gesture "$start" '^touchprobe: gesture two began$' >/dev/null || gesture_fail "$name: no begin event"
  if [ "$name" = drag2 ]; then
    wait_gesture "$start" '^touchprobe: gesture two moved$' >/dev/null || gesture_fail "$name: no move event"
  fi
  gesture_frame "$name" --region "${label_region[@]}" --after "${ended##* }" "$frame_hash"
}
gesture_scroll() {
  local start before_y event frame_hash
  local scroll_region=(51 650 351 780)
  gesture_frame before-scroll --region "${scroll_region[@]}"
  start=$(( $(wc -l < "$LOG") + 1 ))
  before_y=$(head -n "$((start - 1))" "$LOG" | awk '
    /^touchprobe: gesture scroll (baseline )?0\.000,-?[0-9]+\.[0-9]+/ {
      split($4 == "baseline" ? $5 : $4, offset, ",")
      y = offset[2]
    } END { if (y != "") print y }')
  [ -n "$before_y" ] || gesture_fail "scroll: no measured vertical offset before input"
  gesture_ui scroll 0 -40 --at 201,710
  event=$(wait_scroll_change "$start" "$before_y") || gesture_fail "scroll: TouchProbe's vertical offset stayed at $before_y"
  printf 'siminput: gesture scroll offset before %s, event %s\n' "$before_y" "$event"
  gesture_frame scroll --region "${scroll_region[@]}" --after "${event##* }" "$frame_hash"
}

gesture_home() {
  local start event frame_hash
  gesture_frame before-home --region "${label_region[@]}"
  start=$(( $(wc -l < "$LOG") + 1 ))
  gesture_ui button home --home-indicator
  event=$(wait_gesture "$start" '^touchprobe: gesture scene resign [1-9][0-9]*$') || gesture_fail "home: scene stayed active"
  wait_gesture "$start" '^touchprobe: gesture scene background$' >/dev/null || gesture_fail "home: scene did not enter the background"
  printf 'siminput: gesture Home scene resigned at %s and entered the background\n' "${event##* }"
  gesture_frame home --region "${label_region[@]}" --after "${event##* }" "$frame_hash"
}

gesture_checks() {
  local status=0
  local label_region=(51 160 351 260)
  : > "$OUT/gesture-frames.txt" || gesture_fail "create frame evidence"
  (gesture_two tap2 110 210 290 210) || status=1
  (gesture_two drag2 110 210 290 210 160 210 240 210 --delta 10 --duration 2) || status=1
  (gesture_scroll) || status=1
  (gesture_home) || status=1
  if [ "$status" -eq 0 ]; then
    echo "siminput: ok tap2, drag2, scroll and Home reached the device and each changed its target pixels"
  fi
  return "$status"
}

run_gesture_checks() {
  if (gesture_checks); then
    return 0
  fi
  if [ "${SIMINPUT_GESTURES:-0}" = 1 ]; then
    fail "gesture checks did not pass"
  fi
  echo "siminput: gesture checks differ (report only)"
}
