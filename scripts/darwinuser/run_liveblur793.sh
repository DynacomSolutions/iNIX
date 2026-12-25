#!/bin/bash
# 14.793 Pass 6: live Lavapipe backboardd GPU blur verification.
# Builds mtlhost, compiles BlurProbe793.app (vertical red/blue split + centred UIVisualEffectView),
# boots it under sim-launch --springboard with softmtl wired to mtlhost on Lavapipe, and checks:
#   1. backboardd connected to mtlhost and executed non-zero Metal work with zero softmtl errors.
#   2. The captured simfb swapchain PNG has solid red on the unblurred left, solid blue on the
#      unblurred right, and a smooth horizontal colour gradient across the seam inside the blur.
# Usage: bash scripts/darwinuser/run_liveblur793.sh OUT_DIR [EVIDENCE_DIR]
set -euo pipefail

OUT=${1:?usage: run_liveblur793.sh OUT_DIR [EVIDENCE_DIR]}
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)
EVIDENCE=${2:-${INIX_SIM_EVIDENCE_DIR:-$OUT/evidence}}
mkdir -p "$EVIDENCE"
EVIDENCE=$(cd "$EVIDENCE" && pwd)

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
SB_UDID=5B865000-0000-4000-8000-000000000865
BID=uk.co.dynacom.inix.blurprobe793
ALIVE=${BLUR793_ALIVE:-240}
TIMEOUT=${BLUR793_TIMEOUT:-1500}

. "$HERE/sb865_seed.sh"

for v in INIX_CLANG INIX_SDK_IPHONESIMULATOR INIX_RCODESIGN SIMROOT INIX_SIM_FRAMEBUFFER INIX_SIMBRIDGE; do
  [ -n "${!v:-}" ] || { echo "liveblur793: $v is not set (source the consumer env.sh)" >&2; exit 2; }
done
SIM_LAUNCH=${INIX_SIM_LAUNCH:-$(command -v sim-launch || true)}
[ -n "$SIM_LAUNCH" ] || { echo "liveblur793: sim-launch not found (set INIX_SIM_LAUNCH)" >&2; exit 2; }

if [ -z "${VK_DRIVER_FILES:-}" ]; then
  lvp=$(ls /usr/share/vulkan/icd.d/lvp_icd*.json 2>/dev/null | head -n 1 || true)
  [ -n "$lvp" ] || { echo "liveblur793: Lavapipe ICD not found under /usr/share/vulkan/icd.d/lvp_icd*.json" >&2; exit 2; }
  export VK_DRIVER_FILES="$lvp"
fi
export INIX_MTL_DEVICE=${INIX_MTL_DEVICE:-llvmpipe}
export LP_NATIVE_VECTOR_WIDTH=${LP_NATIVE_VECTOR_WIDTH:-256}
if [ -n "${INIX_LLVM_BIN:-}" ]; then
  export INIX_LLVM_DIS=${INIX_LLVM_DIS:-"$INIX_LLVM_BIN/llvm-dis"}
  export INIX_LLVM_LINK=${INIX_LLVM_LINK:-"$INIX_LLVM_BIN/llvm-link"}
fi

work=$(mktemp -d "$OUT/liveblur793.XXXXXX")
host=
evict_pid=
watch_pid=
frame_watch_pid=
phases_pid=
sim_pid=
save_evidence() {
  mkdir -p "$EVIDENCE" 2>/dev/null || return 0
  for f in "$work/build.log" "$work/mtlhost.log" "$work/sim-launch.out" "$work/phases.txt" "$work/blur.png" "$work/backboardd.log" "$work/verify.log"; do
    [ -f "$f" ] && cp "$f" "$EVIDENCE/" 2>/dev/null || true
  done
  if [ -n "${SL:-}" ] && [ -d "$SL" ]; then
    find "$SL" -name "launch-${BID}.log" -exec cp {} "$EVIDENCE/launch-${BID}.log" \; 2>/dev/null || true
  fi
}
cleanup() {
  if [ -n "$frame_watch_pid" ]; then
    kill "$frame_watch_pid" 2>/dev/null || true
    wait "$frame_watch_pid" 2>/dev/null || true
  fi
  if [ -n "$watch_pid" ]; then
    kill "$watch_pid" 2>/dev/null || true
    wait "$watch_pid" 2>/dev/null || true
  fi
  if [ -n "$phases_pid" ]; then
    : > "$work/.launched" 2>/dev/null || true
    kill "$phases_pid" 2>/dev/null || true
    wait "$phases_pid" 2>/dev/null || true
  fi
  if [ -n "$sim_pid" ]; then
    kill "$sim_pid" 2>/dev/null || true
    wait "$sim_pid" 2>/dev/null || true
  fi
  if [ -n "$evict_pid" ]; then
    kill "$evict_pid" 2>/dev/null || true
    wait "$evict_pid" 2>/dev/null || true
  fi
  if [ -n "$host" ]; then
    kill "$host" 2>/dev/null || true
    wait "$host" 2>/dev/null || true
  fi
  save_evidence
  rm -rf "$work"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

mkdir -p "$work/tmp" "$work/gpu" "$work/frames"
export INIX_MTL_TMPDIR="$work/tmp"
export INIX_AIR_CACHE=${INIX_AIR_CACHE:-"$work/air-cache"}
mkdir -p "$INIX_AIR_CACHE"
export INIX_AIR_JOBS=${INIX_AIR_JOBS:-$(nproc 2>/dev/null || echo 1)}

softmtl=${INIX_SIM_SOFTMTL:-"$work/libinix_softmtl.dylib"}
target=${INIX_SIM_TARGET:-arm64-apple-ios18.0-simulator}

# 1. Build mtlhost, softmtl (if not prebuilt by setup), and BlurProbe793.app.
APP="$work/BlurProbe793.app"
mkdir -p "$APP"
cp "$HERE/fixtures/blurprobe793-Info.plist" "$APP/Info.plist"
{
  if [ -z "${INIX_SIM_SOFTMTL:-}" ]; then
    INIX_SIM_TARGET="$target" sh "$HERE/softmtl/build.sh" --sim "$softmtl"
  fi
  sh "$HERE/softmtl/hostbuild.sh" "$work/mtlhost"
  "$INIX_CLANG" --target=arm64-apple-ios16.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" -fuse-ld=lld \
    -fobjc-arc -Wall -Wextra -Werror -framework UIKit -framework Foundation -framework CoreGraphics \
    -o "$APP/BlurProbe793" "$HERE/fixtures/blurprobe793.m"
  "$INIX_RCODESIGN" sign "$APP"
} >"$work/build.log" 2>&1 || { tail -40 "$work/build.log" >&2; exit 1; }

# 2. Start mtlhost against Lavapipe (match bridge717.py INIX_AIR_MATSYNC so INIX_AIR_CACHE hits).
INIX_AIR_MATSYNC="${INIX_AIR_MATSYNC:-scratch}" INIX_MTLHOST_TRACE="${INIX_MTLHOST_TRACE:-1}" \
  timeout -k 5 "$((TIMEOUT + 120))" "$work/mtlhost" "$work/gpu" >"$work/mtlhost.log" 2>&1 &
host=$!
for ((i = 0; i < 100; i++)); do
  [ ! -p "$work/gpu/resp" ] || break
  kill -0 "$host"
  sleep 0.1
done
test -p "$work/gpu/resp"

# 3. Resolve SIM_LAUNCH_HOME to reuse the LaunchServices seed when available.
SL="$work/sl"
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
export SIM_LAUNCH_HOME="$SL"

python3 -I "$HERE/sb865_evict.py" "${inix_home:-$SIMROOT}" &
evict_pid=$!
timeout "${SB865_EVICT_WAIT:-180}" tail --pid="$evict_pid" -f /dev/null 2>/dev/null \
  || echo "liveblur793: page cache evict still running: continuing"

cg() { local c; c=$(sed -n 's/^0:://p' /proc/self/cgroup); cat "/sys/fs/cgroup$c/$1" 2>/dev/null || echo "unknown"; }
cgsrc() { local c; c=$(sed -n 's/^0:://p' /proc/self/cgroup); echo "/sys/fs/cgroup$c/$1"; }
cgstat() {
  local ms cs
  ms=$({ grep -E '^(anon|file|file_dirty|file_writeback|active_file|inactive_file) ' "$(cgsrc memory.stat)" 2>/dev/null || true; } | tr '\n' ' ')
  cs=$({ grep -E '^(usage_usec|nr_periods|nr_throttled|throttled_usec) ' "$(cgsrc cpu.stat)" 2>/dev/null || true; } | tr '\n' ' ')
  echo "liveblur793: $1 memory.stat ${ms}memory.current $(cg memory.current)"
  echo "liveblur793: $1 cpu.stat ${cs}cpu.max $(cg cpu.max)"
}

# 4. Boot BlurProbe793.app under SpringBoard with softmtl scoped ONLY to com.apple.backboardd.
# Leaving INIX_SOFTMTL unset keeps SpringBoard, AccessibilityUIServer, PosterBoard and other
# daemons on their proven sb865 CPU path instead of receiving a stub Metal device with no GPU.
unset INIX_SOFTMTL INIX_SOFTMTL_GPU || true
export INIX_SFB_FRAME_DIR="$work/frames"
export INIX_JOB_ENV_com_apple_backboardd="DYLD_INSERT_LIBRARIES=$softmtl INIX_SOFTMTL_GPU=$work/gpu INIX_SOFTMTL_TRACE=1 INIX_SFB_FRAME_DIR=$work/frames INIX_SFB_KEEP=16"

PH="$work/phases.txt"
attempt=1
while :; do
  rm -rf "$SL" "$work/blur.png" "$work/frames" "$work/.launched" "$work/.frame-ready"
  mkdir -p "$SL" "$work/frames"
  if [ "$SL" != "$work/sl" ]; then
    ln -sfn "$SL" "$work/sl"
  fi
  : > "$PH"
  sb865_seed "${INIX_SB_LSD_SEED:-}" "$SIM_LAUNCH_HOME" "$SB_UDID"
  cgstat "before-launch-$attempt"
  T0MONO=$(python3 -I -c 'import time; print("%.3f" % time.clock_gettime(time.CLOCK_MONOTONIC))')
  t0=$(date +%s); rc=0
  python3 -I "$HERE/sb865_phases.py" watch "$work" "$PH" "$T0MONO" &
  phases_pid=$!
  "$SIM_LAUNCH" --udid "$SB_UDID" --springboard \
    --wait-log "blurprobe793: ready key=1" \
    --alive "$ALIVE" \
    --done-file "$work/.frame-ready" \
    --screenshot "$work/blur.png" \
    --timeout "$TIMEOUT" \
    "$APP" >"$work/sim-launch.out" 2>&1 &
  sim_pid=$!
  python3 -I - "$work/frames" "$work/.frame-ready" "$sim_pid" "${BLUR793_WATCH_POLL:-2}" "${BLUR793_WATCH_FLUSH:-2}" <<'FRAME_WATCH_PY' &
import glob
import os
import struct
import sys
import time

frames_dir, done_file = sys.argv[1], sys.argv[2]
sim_pid = int(sys.argv[3])
poll_s = float(sys.argv[4])
flush_s = float(sys.argv[5])

def pid_alive(pid):
    if pid <= 0:
        return True
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True

def safe_mtime(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0

def frame_ready(path):
    try:
        with open(path, "rb") as f:
            hdr = f.read(20)
            if len(hdr) < 20:
                return False
            magic, fw, fh, bpr, pf = struct.unpack("<5I", hdr)
            if magic != 0x46424653 or not fw or not fh or bpr < fw * 4:
                return False
            if os.fstat(f.fileno()).st_size < 20 + fh * bpr:
                return False
            f.seek(20 + (fh // 2) * bpr)
            row = f.read(fw * 4)
            if len(row) < fw * 4:
                return False
    except OSError:
        return False
    fmt = pf.to_bytes(4, "big").decode("latin1")
    lo = ((fw * 10) // 100) * 4
    ro = ((fw * 90) // 100) * 4
    if fmt == "BGRA":
        l_r, l_g, l_b = row[lo + 2], row[lo + 1], row[lo]
        r_r, r_g, r_b = row[ro + 2], row[ro + 1], row[ro]
    else:
        l_r, l_g, l_b = row[lo], row[lo + 1], row[lo + 2]
        r_r, r_g, r_b = row[ro], row[ro + 1], row[ro + 2]
    return l_r >= 220 and l_g <= 35 and l_b <= 35 and r_r <= 35 and r_g <= 35 and r_b >= 220

def list_frames():
    try:
        paths = glob.glob(os.path.join(frames_dir, "sfbframe-*-last.raw"))
    except OSError:
        return []
    return sorted(paths, key=safe_mtime, reverse=True)

while pid_alive(sim_pid):
    if any(frame_ready(path) for path in list_frames()):
        time.sleep(flush_s)
        if not pid_alive(sim_pid):
            break
        latest = list_frames()
        if latest and frame_ready(latest[0]):
            try:
                with open(done_file, "wb"):
                    pass
            except OSError:
                pass
            sys.exit(0)
    time.sleep(poll_s)
FRAME_WATCH_PY
  frame_watch_pid=$!
  (
    while kill -0 "$sim_pid" 2>/dev/null; do
      if ! kill -0 "$host" 2>/dev/null; then
        echo "liveblur793: mtlhost (pid $host) exited early; stopping sim-launch (pid $sim_pid)" >&2
        kill "$sim_pid" 2>/dev/null || true
        break
      fi
      sleep 1
    done
  ) &
  watch_pid=$!
  wait "$sim_pid" || rc=$?
  sim_pid=
  : > "$work/.launched"
  wait "$phases_pid" 2>/dev/null || true
  phases_pid=
  kill "$frame_watch_pid" 2>/dev/null || true
  wait "$frame_watch_pid" 2>/dev/null || true
  frame_watch_pid=
  kill "$watch_pid" 2>/dev/null || true
  wait "$watch_pid" 2>/dev/null || true
  watch_pid=
  echo "liveblur793: sim-launch rc $rc in $(( $(date +%s) - t0 )) s (attempt $attempt); cgroup memory.peak $(cg memory.peak) bytes"
  ph_lines=$({ grep -vE '^(memory|cpu) ' "$PH" 2>/dev/null || true; } | tr '\n' ',' | sed 's/,$//; s/,/, /g')
  ph_mem=$({ grep '^memory' "$PH" 2>/dev/null || true; } | head -n 1)
  echo "liveblur793: phases (seconds since the launch): ${ph_lines}; ${ph_mem}"
  python3 -I "$HERE/sb865_phases.py" summary "$PH" || true
  cgstat "after-launch-$attempt"
  cat "$work/sim-launch.out"
  [ $rc -eq 75 ] && [ $attempt -lt 2 ] || break
  echo "liveblur793: app started twice (rc 75), retrying once with fresh device"
  attempt=$((attempt + 1))
done

launch_log=$(find "$SL" -name "launch-${BID}.log" 2>/dev/null | head -n 1 || true)
if [ -n "$launch_log" ] && [ -f "$launch_log" ]; then
  cp "$launch_log" "$work/backboardd.log"
else
  : >"$work/backboardd.log"
fi

if [ "$rc" -ne 0 ] || [ ! -s "$work/blur.png" ]; then
  echo "liveblur793: FAIL sim-launch rc=$rc or missing blur.png" >&2
  echo "--- mtlhost.log (last 100 lines) ---" >&2
  tail -n 100 "$work/mtlhost.log" 2>/dev/null >&2 || true
  grep -a -E 'softmtl:|blurprobe793:|sim-launch:' "$work/backboardd.log" "$work/sim-launch.out" 2>/dev/null | tail -n 60 >&2 || true
  exit 1
fi

# 5. Deterministic assertions on backboardd/mtlhost logs and blur.png.
python3 -I - "$work/backboardd.log" "$work/mtlhost.log" "$work/blur.png" "$work/frames" <<'PY' | tee "$work/verify.log"
import glob
import os
import re
import struct
import sys
import zlib

log_path, host_log_path, png_path, frames_dir = sys.argv[1:5]
log = open(log_path, "r", encoding="utf-8", errors="replace").read()
host_log = open(host_log_path, "r", encoding="utf-8", errors="replace").read()

errors = []

# --- Assertion 1: backboardd connected to mtlhost and ran non-zero Metal work ---
if "softmtl: gpu: bridge to mtlhost" not in log:
    errors.append("missing 'softmtl: gpu: bridge to mtlhost' in backboardd log")

total_dispatches = 0
total_draws = 0
for m in re.finditer(r"softmtl: gpu: ran (\d+) dispatches and (\d+) draws on mtlhost", log):
    total_dispatches += int(m.group(1))
    total_draws += int(m.group(2))
for m in re.finditer(r"softmtl: gpu: summary: \d+ runs on mtlhost \((\d+) dispatches, (\d+) draws\)", log):
    total_dispatches = max(total_dispatches, int(m.group(1)))
    total_draws = max(total_draws, int(m.group(2)))

if total_dispatches == 0 and total_draws == 0:
    errors.append("backboardd executed zero Metal dispatches and zero draws on mtlhost")

forbidden_patterns = (
    (r"softmtl:(?: gpu:)? not executed", "softmtl: not executed"),
    (r"softmtl: gpu: ignored\b", "softmtl: gpu: ignored"),
    (r"softmtl: miss INXDevice\b", "softmtl: miss INXDevice"),
    (r"softmtl: gpu: the bridge to mtlhost is lost", "bridge lost"),
)
for rx, label in forbidden_patterns:
    hits = re.findall(rf"^.*{rx}.*$", log, flags=re.M)
    if hits:
        sample = "; ".join(h.strip() for h in hits[:5])
        errors.append(f"found {len(hits)} '{label}' line(s): {sample}")

# --- Assertion 2: PNG geometry and blur gradient across the red/blue seam ---
def decode_rgba_png(path):
    data = open(path, "rb").read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"{path}: invalid PNG signature")
    pos = 8
    w = h = bit_depth = color_type = None
    idat = bytearray()
    while pos + 8 <= len(data):
        length, ctype = struct.unpack(">I4s", data[pos:pos + 8])
        chunk = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            w, h, bit_depth, color_type, comp, filt, interlace = struct.unpack(">IIBBBBB", chunk)
            if (bit_depth, color_type, comp, filt, interlace) != (8, 6, 0, 0, 0):
                raise ValueError(f"unsupported PNG format: {(bit_depth, color_type, comp, filt, interlace)}")
        elif ctype == b"IDAT":
            idat.extend(chunk)
        elif ctype == b"IEND":
            break
    if not w or not h:
        raise ValueError(f"{path}: missing IHDR")
    raw = zlib.decompress(bytes(idat))
    stride = w * 4
    expected = h * (stride + 1)
    if len(raw) != expected:
        raise ValueError(f"{path}: decompressed size {len(raw)} != {expected}")
    rows = []
    prev = bytes(stride)
    for y in range(h):
        off = y * (stride + 1)
        ftype = raw[off]
        scan = bytearray(raw[off + 1:off + 1 + stride])
        if ftype == 0:
            pass
        elif ftype == 1:
            for i in range(4, stride):
                scan[i] = (scan[i] + scan[i - 4]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                scan[i] = (scan[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                a = scan[i - 4] if i >= 4 else 0
                b = prev[i]
                scan[i] = (scan[i] + ((a + b) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                a = scan[i - 4] if i >= 4 else 0
                b = prev[i]
                c = prev[i - 4] if i >= 4 else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                scan[i] = (scan[i] + pr) & 0xFF
        else:
            raise ValueError(f"unsupported PNG filter {ftype}")
        prev = bytes(scan)
        rows.append(prev)
    return w, h, rows

w, h, rows = decode_rgba_png(png_path)
def pixel(x, y):
    row = rows[y]
    o = x * 4
    return row[o], row[o + 1], row[o + 2]

# Unblurred reference regions: left margin (x=10%), right margin (x=90%), middle y=50%.
mid_y = h // 2
left_x = max(8, w // 10)
right_x = min(w - 9, (w * 9) // 10)
l_r, l_g, l_b = pixel(left_x, mid_y)
r_r, r_g, r_b = pixel(right_x, mid_y)

if not (l_r >= 220 and l_g <= 35 and l_b <= 35):
    errors.append(f"unblurred left pixel at ({left_x},{mid_y}) is RGB=({l_r},{l_g},{l_b}), expected solid red")
if not (r_r <= 35 and r_g <= 35 and r_b >= 220):
    errors.append(f"unblurred right pixel at ({right_x},{mid_y}) is RGB=({r_r},{r_g},{r_b}), expected solid blue")

# Scan horizontally across the centred blur region (x from 30% to 70% at y=50%).
bx0 = (w * 30) // 100
bx1 = (w * 70) // 100
scan_pixels = [pixel(x, mid_y) for x in range(bx0, bx1 + 1)]
distinct_rgb = len(set(scan_pixels))
# Count pixels that are genuinely intermediate between red-dominant and blue-dominant
# (both R and B non-trivial, or transitioning smoothly across the seam).
mid_seam = [rgb for rgb in scan_pixels if abs(rgb[0] - rgb[2]) < 180]
# Measure max adjacent pixel step in (R - B) across the seam to ensure there is no 1-pixel hard step.
diffs = [rgb[0] - rgb[2] for rgb in scan_pixels]
max_step = max((abs(diffs[i + 1] - diffs[i]) for i in range(len(diffs) - 1)), default=0)

# Left side of blur must lean redder than right side of blur (not a solid fill).
blur_left = scan_pixels[0]
blur_right = scan_pixels[-1]
if (blur_left[0] - blur_left[2]) <= (blur_right[0] - blur_right[2]) + 20:
    errors.append(
        f"blur region does not transition from red to blue: left={blur_left}, right={blur_right}"
    )
if distinct_rgb < 12:
    errors.append(
        f"blur region has only {distinct_rgb} distinct RGB values across x={bx0}..{bx1} (expected >= 12)"
    )
if len(mid_seam) < 10:
    errors.append(
        f"blur seam has only {len(mid_seam)} intermediate pixels with |R-B|<180 (expected >= 10)"
    )
if max_step > 80:
    errors.append(
        f"blur seam has a sharp step of {max_step} in (R-B) between adjacent pixels (expected <= 80)"
    )

print(
    f"liveblur793: png={w}x{h} dispatches={total_dispatches} draws={total_draws} "
    f"left_rgb=({l_r},{l_g},{l_b}) right_rgb=({r_r},{r_g},{r_b}) "
    f"blur_left={blur_left} blur_right={blur_right} "
    f"distinct_rgb={distinct_rgb} intermediate={len(mid_seam)} max_step={max_step}"
)

if errors:
    from collections import Counter
    non_black = 0
    min_x, min_y, max_x, max_y = w, h, -1, -1
    colours = Counter()
    for y, row in enumerate(rows):
        for x in range(w):
            o = x * 4
            rgb = (row[o], row[o + 1], row[o + 2])
            colours[rgb] += 1
            if rgb != (0, 0, 0):
                non_black += 1
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y
    bbox = f"({min_x},{min_y})..({max_x},{max_y})" if non_black else "none"
    top8 = ", ".join(f"{rgb}:{cnt}" for rgb, cnt in colours.most_common(8))
    print(
        f"liveblur793: pixel-summary non_black={non_black}/{w * h} bbox={bbox} top8=[{top8}]",
        file=sys.stderr,
    )
    probe_lines = [ln.strip() for ln in log.splitlines() if "blurprobe793:" in ln]
    if probe_lines:
        print("liveblur793: probe-log: " + " | ".join(probe_lines[-8:]), file=sys.stderr)
    # Log SimFramebuffer submit count, timestamps, and last kept frame summaries to distinguish
    # boot-logo fade timing from rendering defects.
    count_files = sorted(glob.glob(os.path.join(frames_dir, "sfbcount-*.txt")))
    for cf in count_files:
        txt = open(cf, "r", encoding="utf-8", errors="replace").read().strip()
        print(f"liveblur793: sfb-count {os.path.basename(cf)}: {txt}", file=sys.stderr)
    time_files = sorted(glob.glob(os.path.join(frames_dir, "sfbtimes-*.txt")))
    for tf in time_files:
        ts_lines = [ln.strip() for ln in open(tf, "r", encoding="utf-8", errors="replace").read().splitlines() if ln.strip()]
        if ts_lines:
            sample = ts_lines if len(ts_lines) <= 10 else ts_lines[:3] + ["..."] + ts_lines[-7:]
            print(
                f"liveblur793: sfb-times {os.path.basename(tf)} (n={len(ts_lines)}): " + ", ".join(sample),
                file=sys.stderr,
            )
    seq_files = sorted(glob.glob(os.path.join(frames_dir, "sfbframe-*-seq-*.raw")))
    for sf in seq_files[-4:]:
        try:
            raw = open(sf, "rb").read()
            if len(raw) >= 20:
                magic, fw, fh, bpr, pf = struct.unpack_from("<5I", raw, 0)
                if magic == 0x46424653 and fw and fh and len(raw) >= 20 + fh * bpr:
                    fmt = pf.to_bytes(4, "big").decode("latin1")
                    sy = fh // 2
                    row_off = 20 + sy * bpr
                    samps = []
                    for pct in (10, 50, 90):
                        sx = (fw * pct) // 100
                        o = row_off + sx * 4
                        c0, c1, c2 = raw[o], raw[o + 1], raw[o + 2]
                        rgb = (c2, c1, c0) if fmt == "BGRA" else (c0, c1, c2)
                        samps.append(f"{pct}%={rgb}")
                    print(
                        f"liveblur793: sfb-seq {os.path.basename(sf)} {fw}x{fh} {fmt} mid-row " + " ".join(samps),
                        file=sys.stderr,
                    )
        except OSError:
            pass
    for err in errors:
        print(f"liveblur793: FAIL {err}", file=sys.stderr)
    if host_log.strip():
        tail = "\n".join(host_log.splitlines()[-20:])
        print(f"liveblur793: mtlhost.log tail:\n{tail}", file=sys.stderr)
    sys.exit(1)

print("liveblur793: PASS")
PY

cp "$work/blur.png" "$OUT/blur.png"
echo "liveblur793: PASS (screenshot at $OUT/blur.png, evidence at $EVIDENCE)"
