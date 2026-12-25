#!/bin/bash
# 10.INIX-912 (render plan R4): the drawn views of the PingApp fixture. `sim-launch --springboard --screenshot` opens the built PingApp.app (a SwiftUI app
# with a WindowGroup scene, examples/xcodegen-protobuf) through SpringBoard and writes the device screen as a PNG. The PNG must be 1206x2622 (the iPhone
# 17 Pro's screen) and equal the Mac's `simctl io screenshot` of the same app (scripts/darwinuser/oracle912.sh records it into
# docs/research/artifacts/inix-912/mac-pingapp-RUNID.png): 99% of the pixels within 8/255, with the status bar masked (its clock and battery are live on the Mac;
# the top 180 pixel rows, 60 points at scale 3, cover the status bar and the Dynamic Island).
# A foreground check compares the shape of the centre label against the same reference.
# While no Mac reference is in the repository the gate is PENDING: the lane takes the screenshot, keeps it as evidence (INIX_SIM_EVIDENCE_DIR/pingshot), prints
# `pingshot: PENDING` and exits 0. A reference in the repository makes the comparison binding.
# Same device identifier and folders as scripts/darwinuser/sb865_linux.sh, so that a LaunchServices seed fits (sb865_seed.sh).
# Needs the consumer environment (env.sh of .github/actions/setup): INIX_SIM_LAUNCH, INIX_SIMBRIDGE, INIX_SIM_FRAMEBUFFER, SIMROOT.
# Time: sim-launch gets PINGSHOT_TIMEOUT (720 s). It reserves PINGSHOT_ALIVE (30 s) after the marker for frame submission and up to 60 s for capture.
# The cache eviction gets SB865_EVICT_WAIT (180 s). check.sh gives the full lane 1200 s by default.
# Usage: pingshot-lane.sh PingApp.app OUT_DIR. Exit 0 when the PNG matches (or the gate is pending); 1 when it differs or is missing; 2 for missing input.
set -euo pipefail
APP=${1:?usage: pingshot-lane.sh PingApp.app OUT_DIR}; OUT=${2:?usage: pingshot-lane.sh PingApp.app OUT_DIR}
HERE=$(cd "$(dirname "$0")" && pwd); R=$(cd "$HERE/../.." && pwd); DU=$R/scripts/darwinuser
SB_UDID=5B865000-0000-4000-8000-000000000865
MASK_TOP=${PINGSHOT_MASK_TOP:-180}
RENDERED='PingApp: foreground frame rendered'
for v in INIX_SIM_LAUNCH INIX_SIMBRIDGE INIX_SIM_FRAMEBUFFER SIMROOT; do
  [ -n "${!v:-}" ] || { echo "pingshot-lane: $v is not set (source the consumer env.sh)" >&2; exit 2; }; done
[ -f "$APP/PingApp" ] || { echo "pingshot-lane: no PingApp executable in $APP" >&2; exit 2; }
mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
. "$DU/sb865_seed.sh"
# sim-launch keeps evidence only when it fails itself: the lane keeps its own logs and the PNG for the CI upload (INIX_SIM_EVIDENCE_DIR)
evidence() {
  local e=${INIX_SIM_EVIDENCE_DIR:-}; [ -n "$e" ] || return 0
  e=$e/pingshot; mkdir -p "$e" 2>/dev/null || return 0
  cp "$OUT"/sim-launch.out "$OUT"/ping.png "$OUT"/imgcmp.txt "$OUT"/diff.png "$e"/ 2>/dev/null || true
  find "${SIM_LAUNCH_HOME:-$OUT/sl}" -path '*/Logs/*.log' -size -20M -exec cp {} "$e"/ \; 2>/dev/null || true
  return 0
}
fail() { evidence; grep -a '^sim-launch: \|^Traceback\|^[A-Za-z]*Error: ' "$OUT/sim-launch.out" 2>/dev/null | tail -n 8 >&2 || true; echo "pingshot: FAIL $*" >&2; exit 1; }
SL=$OUT/sl
inix_home=${INIX_HOME:-}
while [ "${inix_home%/}" != "$inix_home" ]; do inix_home=${inix_home%/}; done
if [ -n "${INIX_SB_LSD_SEED:-}" ] && [ -f "$INIX_SB_LSD_SEED/BUILDINFO" ] && [ -r "$INIX_SB_LSD_SEED/BUILDINFO" ] &&
   [ -n "$inix_home" ] && [ "${inix_home#/}" != "$inix_home" ]; then
  seed_sl=$(sed -n '/^sl /{s///p;q;}' "$INIX_SB_LSD_SEED/BUILDINFO" 2>/dev/null || true)
  want_sl="$inix_home/consumer-ci/sb865/sl"
  if [ "$seed_sl" = "$want_sl" ] &&
     [ ! -L "$inix_home" ] && [ ! -L "$inix_home/consumer-ci" ] &&
     [ ! -L "$inix_home/consumer-ci/sb865" ] && [ ! -L "$seed_sl" ]; then
    real_home=$(realpath -m "$inix_home" 2>/dev/null || true)
    real_sl=$(realpath -m "$seed_sl" 2>/dev/null || true)
    if [ -n "$real_home" ] && [ "$real_sl" = "$real_home/consumer-ci/sb865/sl" ] &&
       [ -z "$(sb865_seed_check "$INIX_SB_LSD_SEED" "$seed_sl" "$SB_UDID" 2>/dev/null || echo invalid)" ]; then
      SL=$seed_sl
    fi
  fi
fi
rm -rf "$SL" "$OUT"/ping.png* "$OUT"/diff.png "$OUT"/imgcmp.txt "$OUT"/preview.png; mkdir -p "$SL"
export SIM_LAUNCH_HOME=$SL
# lshost sends stderr from jobs submitted by runningboardd to this device launch log.
launch_log=$SIM_LAUNCH_HOME/$SB_UDID/Logs/launch-dev.inix.pingapp.log
report_rendered() {
  if grep -asqFx "$RENDERED" "$launch_log" "$OUT/sim-launch.out"; then
    echo "pingshot: PingApp reported a rendered foreground frame"
  else
    echo "pingshot: no rendered foreground frame report"
  fi
}
sb865_seed "${INIX_SB_LSD_SEED:-}" "$SIM_LAUNCH_HOME" "$SB_UDID"
python3 -I "$DU/sb865_evict.py" "${inix_home:-$SIMROOT}" & ep=$!
trap 'kill "$ep" 2>/dev/null || true' EXIT   # exact PID of the evict only
timeout "${SB865_EVICT_WAIT:-180}" tail --pid="$ep" -f /dev/null 2>/dev/null || echo "pingshot: page cache evict still running: the lane goes on"
t0=$(date +%s); rc=0
"$INIX_SIM_LAUNCH" --udid "$SB_UDID" --springboard --wait-log "$RENDERED" --wait-log-exact --alive "${PINGSHOT_ALIVE:-30}" \
  --screenshot "$OUT/ping.png" --timeout "${PINGSHOT_TIMEOUT:-720}" "$APP" > "$OUT/sim-launch.out" 2>&1 || rc=$?
echo "pingshot: sim-launch rc $rc, $(( $(date +%s) - t0 )) s"
[ $rc -eq 0 ] || { report_rendered; tail -n 40 "$OUT/sim-launch.out" >&2; fail "sim-launch --springboard --screenshot rc $rc"; }
grep -a '^PingApp: ' "$OUT/sim-launch.out" | head -n 5 || true
grep -q "^screenshot $OUT/ping.png 1206x2622\$" "$OUT/sim-launch.out" && [ -s "$OUT/ping.png" ] || { tail -n 20 "$OUT/sim-launch.out" >&2; fail "sim-launch --screenshot wrote no 1206x2622 PNG"; }
echo "pingshot: $(grep -a '^screenshot ' "$OUT/sim-launch.out")"
REF=$(ls "${PINGSHOT_REF_DIR:-$R/docs/research/artifacts/inix-912}"/mac-pingapp-*.png 2>/dev/null | sort | tail -n 1 || true)
if [ -z "$REF" ]; then
  evidence
  echo "pingshot: PENDING no Mac reference in docs/research/artifacts/inix-912 (run mac-parity-regression.yml with xcode27 and pingapp_reference, then record the PNG); the Linux screenshot is kept as evidence"
  exit 0
fi
# The label is at x=519..688, y=1334..1380 in the Mac capture. Include a margin on all sides to detect extra or shifted pixels.
python3 -I "$DU/imgcmp.py" "$OUT/ping.png" "$REF" --mask-top "$MASK_TOP" --foreground 500,1320,206,75 \
  --diff "$OUT/diff.png" > "$OUT/imgcmp.txt" 2>&1 && icrc=0 || icrc=$?
cat "$OUT/imgcmp.txt"
if [ "$icrc" -ne 0 ]; then
  report_rendered
  # Keep a small preview in the job log if the screenshot artefact is unavailable.
  # Include only the compared screen area. Keep the native PNG for the artefact.
  if [ "$icrc" -eq 1 ]; then
    python3 -IB - "$DU" "$OUT/ping.png" "$OUT/preview.png" "$MASK_TOP" <<'PY' || echo "pingshot: preview unavailable"
import base64
import hashlib
from pathlib import Path
import sys

sys.path.insert(0, sys.argv[1])
from imgcmp import read_png, write_png

capture, preview = map(Path, sys.argv[2:4])
mask_top = int(sys.argv[4])
width, height, rgba = read_png(capture)
if (width, height) != (1206, 2622):
    sys.exit("pingshot: unexpected size for preview")

step = 20
width_small, height_small = width // step, (height - mask_top) // step
sample = bytearray()
for y in range(height_small):
    row = (mask_top + y * step + step // 2) * width
    for x in range(width_small):
        offset = 4 * (row + x * step + step // 2)
        sample.extend(rgba[offset:offset + 4])
write_png(preview, width_small, height_small, sample)

black = int.from_bytes(b"\x00\x00\x00\xff", sys.byteorder)
pixels = memoryview(rgba)[mask_top * width * 4:].cast("I")
print(f"pingshot: opaque black pixels below mask {sum(pixel == black for pixel in pixels)}/{len(pixels)}")
print(f"pingshot: native Linux PNG SHA-256 {hashlib.sha256(capture.read_bytes()).hexdigest()}")
payload = base64.b64encode(preview.read_bytes()).decode("ascii")
if len(payload) > 40_000:
    sys.exit("pingshot: preview exceeds base64 size limit")
# Keep the block within the consumer check's last 40 failure lines.
print(f"--- pingshot preview PNG base64 ({width_small}x{height_small}, first {mask_top} rows excluded)")
for offset in range(0, len(payload), 2048):
    print(payload[offset:offset + 2048])
print("--- end pingshot preview PNG base64")
PY
  fi
  fail "the PingApp screen differs from the Mac's (see $OUT/imgcmp.txt, $OUT/diff.png)"
fi
evidence
echo "pingshot: ok the PingApp screen equals the Mac's screenshot (99% within 8/255, top $MASK_TOP rows masked, label foreground matches)"
