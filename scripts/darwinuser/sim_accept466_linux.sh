#!/bin/bash
# 10.466: Live iOS Simulator acceptance lane on k3s Linux runners under dxrun (`sim-launch --springboard`):
#   Check A (System Share Sheet): builds ShareProbe.app (fixtures/shareprobe.m), launches it with
#     `sim-launch --springboard --sharesheet --screenshot "$OUT/share.png"`, verifies
#     `shareprobe: window key=1`, `shareprobe: presented UIActivityViewController=1`,
#     non-nil `shareprobe: presentedViewController=...`, no `ext_allowed()` refusal for
#     SharingUIService/ShareSheet, and a valid non-blank 1206x2622 PNG.
#   Check B (Mobile Safari): locates MobileSafari.app inside $SIMROOT (Applications/ or Cryptexes/),
#     launches `com.apple.mobilesafari` in place with `sim-launch --springboard --webkit --screenshot "$OUT/safari.png"`,
#     verifies no installd copy error, no `ext_allowed()` refusal for WebKit/mobilesafari,
#     and a valid non-blank 1206x2622 PNG.
#
# Uses INIX_SB_LSD_SEED (same seeded LaunchServices DB as springboard/pingshot) and sb865_evict.py.
# Usage: bash scripts/darwinuser/sim_accept466_linux.sh [--only share|safari|all] OUT_DIR
set -euo pipefail

ONLY=all
while [ $# -gt 0 ]; do
  case "$1" in
    --only)
      [ $# -ge 2 ] || { echo "usage: sim_accept466_linux.sh [--only share|safari|all] OUT_DIR" >&2; exit 2; }
      ONLY=$2
      shift 2
      ;;
    --only=*)
      ONLY=${1#--only=}
      shift
      ;;
    -h|--help)
      echo "usage: sim_accept466_linux.sh [--only share|safari|all] OUT_DIR"
      exit 0
      ;;
    --)
      shift
      break
      ;;
    -*)
      echo "simaccept466: unknown option: $1" >&2
      exit 2
      ;;
    *)
      break
      ;;
  esac
done
case "$ONLY" in
  share|safari|all) ;;
  *) echo "simaccept466: invalid --only value: $ONLY (want share, safari, or all)" >&2; exit 2 ;;
esac

OUT=${1:?usage: sim_accept466_linux.sh [--only share|safari|all] OUT_DIR}
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)
HERE=$(cd "$(dirname "$0")" && pwd)
SB_UDID=5B865000-0000-4000-8000-000000000865
SHARE_BID=uk.co.dynacom.inix.shareprobe
SAFARI_BID=com.apple.mobilesafari
SHARE_ALIVE=${ACCEPT466_SHARE_ALIVE:-15}
SAFARI_ALIVE=${ACCEPT466_SAFARI_ALIVE:-240}
SHARE_TIMEOUT=${ACCEPT466_SHARE_TIMEOUT:-900}
SAFARI_TIMEOUT=${ACCEPT466_SAFARI_TIMEOUT:-1200}
LANE_T0=$(date +%s)

. "$HERE/sb865_seed.sh"

for v in INIX_CLANG INIX_SDK_IPHONESIMULATOR INIX_RCODESIGN SIMROOT INIX_SIM_FRAMEBUFFER INIX_SIMBRIDGE; do
  [ -n "${!v:-}" ] || { echo "simaccept466: $v is not set (source the consumer env.sh)" >&2; exit 2; }
done
SIM_LAUNCH=${INIX_SIM_LAUNCH:-$(command -v sim-launch || true)}
[ -n "$SIM_LAUNCH" ] || { echo "simaccept466: sim-launch not found (set INIX_SIM_LAUNCH)" >&2; exit 2; }

save_evidence() {
  local e=${INIX_SIM_EVIDENCE_DIR:-}
  [ -n "$e" ] || return 0
  e=$e/simaccept466
  mkdir -p "$e" 2>/dev/null || return 0
  for f in share-launch.log share.png safari-launch.log safari.png; do
    [ -f "$OUT/$f" ] && cp "$OUT/$f" "$e/" 2>/dev/null || true
  done
  for base in share-sim-launch safari-sim-launch; do
    [ -f "$OUT/$base.out" ] && cp "$OUT/$base.out" "$e/$base.log" 2>/dev/null || true
  done
  if [ -n "${SIM_LAUNCH_HOME:-}" ] && [ -d "$SIM_LAUNCH_HOME" ]; then
    find "$SIM_LAUNCH_HOME" -path '*/Logs/*.log' -size -50M -exec cp {} "$e/" \; 2>/dev/null || true
  fi
  return 0
}

fail() {
  save_evidence
  for f in "$OUT/share-sim-launch.out" "$OUT/safari-sim-launch.out"; do
    [ -f "$f" ] || continue
    grep -a '^sim-launch: \|^Traceback\|^[A-Za-z]*Error: ' "$f" 2>/dev/null | tail -n 8 >&2 || true
  done
  if [ -f "$OUT/share-launch.log" ]; then
    grep -a 'shareprobe:' "$OUT/share-launch.log" 2>/dev/null | tail -n 30 >&2 || true
    grep -a -E 'SharingUIService|ShareSheet|ext_allowed|submitExtension.*Shar' "$OUT/share-launch.log" 2>/dev/null | grep -av 'Posters\|Poster' | tail -n 20 >&2 || true
  fi
  if [ -f "$OUT/safari-launch.log" ]; then
    grep -a -B 8 -A 18 -E 'Terminating app|uncaught exception|NSException' "$OUT/safari-launch.log" 2>/dev/null | tail -n 50 >&2 || true
    grep -a -E 'MobileSafari|WebKit|ext_allowed|submitExtension|sfbframe|backboardd|SpringBoard|containermanager' "$OUT/safari-launch.log" 2>/dev/null | grep -av 'Posters\|Poster\|look-up \|msg id \|unknown ' | tail -n 40 >&2 || true
  fi
  echo "simaccept466: FAIL $*" >&2
  exit 1
}

# Resolve SIM_LAUNCH_HOME so INIX_SB_LSD_SEED matches its fixed BUILDINFO path when available.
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
export SIM_LAUNCH_HOME=$SL

# Evict setup page cache before launching SpringBoard so memory stays clean.
python3 -I "$HERE/sb865_evict.py" "${inix_home:-$SIMROOT}" &
ep=$!
trap 'kill "$ep" 2>/dev/null || true' EXIT
timeout "${SB865_EVICT_WAIT:-180}" tail --pid="$ep" -f /dev/null 2>/dev/null \
  || echo "simaccept466: page cache evict still running: continuing"

rm -rf "$OUT/work" "$OUT/share.png" "$OUT/safari.png" "$OUT/share-launch.log" "$OUT/safari-launch.log"
mkdir -p "$OUT/work"

# --- Check A: System Share Sheet (UIActivityViewController / SharingUIService) ---
if [ "$ONLY" = "all" ] || [ "$ONLY" = "share" ]; then
  P=$OUT/work/ShareProbe.app
  mkdir -p "$P"
  cp "$HERE/fixtures/shareprobe-Info.plist" "$P/Info.plist"
  "$INIX_CLANG" --target=arm64-apple-ios16.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" -fuse-ld=lld -fobjc-arc \
    -framework UIKit -framework Foundation -framework CoreGraphics \
    -o "$P/ShareProbe" "$HERE/fixtures/shareprobe.m" || fail "clang ShareProbe"
  "$INIX_RCODESIGN" sign "$P" > "$OUT/work/shareprobe-sign.log" 2>&1 \
    || { cat "$OUT/work/shareprobe-sign.log" >&2; fail "rcodesign sign ShareProbe.app"; }

  echo "simaccept466: === Check A: ShareSheet (ShareProbe.app) ==="
  attempt=1
  while :; do
    rm -rf "$SL" "$OUT/share.png"
    mkdir -p "$SL"
    sb865_seed "${INIX_SB_LSD_SEED:-}" "$SIM_LAUNCH_HOME" "$SB_UDID"
    t0=$(date +%s); rc=0
    "$SIM_LAUNCH" --udid "$SB_UDID" --springboard --sharesheet \
      --wait-log "shareprobe: presented UIActivityViewController=1" \
      --alive "$SHARE_ALIVE" \
      --screenshot "$OUT/share.png" \
      --timeout "$SHARE_TIMEOUT" \
      "$P" > "$OUT/share-sim-launch.out" 2>&1 || rc=$?
    echo "simaccept466: Check A sim-launch rc $rc, $(( $(date +%s) - t0 )) s (attempt $attempt)"
    cat "$OUT/share-sim-launch.out"
    [ $rc -eq 75 ] && [ $attempt -lt 2 ] || break
    echo "simaccept466: Check A relaunched twice (rc 75), retrying once with fresh device"
    attempt=$((attempt + 1))
  done

  share_log=$(find "$SL" -name "launch-${SHARE_BID}.log" 2>/dev/null | head -n 1 || true)
  [ -n "$share_log" ] && cp "$share_log" "$OUT/share-launch.log" || : > "$OUT/share-launch.log"

  [ $rc -eq 0 ] \
    && grep -q "^${SHARE_BID}: [0-9][0-9]*\$" "$OUT/share-sim-launch.out" \
    && grep -q "^alive after " "$OUT/share-sim-launch.out" \
    && grep -q "^terminated\$" "$OUT/share-sim-launch.out" \
    && grep -q "^screenshot $OUT/share.png 1206x2622\$" "$OUT/share-sim-launch.out" \
    || fail "Check A (ShareSheet): sim-launch failed (rc $rc)"

  python3 -I "$HERE/sim_accept466.py" --check-share-log "$OUT/share-launch.log" --sim-launch-out "$OUT/share-sim-launch.out" \
    || fail "Check A (ShareSheet): ShareProbe log gate failed"
  python3 -I "$HERE/sim_accept466.py" --check-png "$OUT/share.png" --expect-size 1206x2622 \
    || fail "Check A (ShareSheet): share.png check failed"
  echo "simaccept466: ok Check A (ShareSheet) passed"
fi

# --- Check B: Mobile Safari (com.apple.mobilesafari) ---
if [ "$ONLY" = "all" ] || [ "$ONLY" = "safari" ]; then
  echo "simaccept466: === Check B: Mobile Safari (com.apple.mobilesafari) ==="
  SAFARI_APP=$(python3 -I "$HERE/sim_accept466.py" --find-safari "$SIMROOT") \
    || fail "Check B (MobileSafari): MobileSafari.app not found in $SIMROOT"
  echo "simaccept466: MobileSafari bundle: $SAFARI_APP"

  # System apps (MobileSafari.app) are not installed through installd, so a pre-seeded
  # var/db/lsd without matching Containers/Data/Application entries leaves _SFSafariIconImageCacheDirectoryPath()
  # returning nil (NSInvalidArgumentException in didFinishLaunchingWithOptions:). Boot a fresh
  # unseeded device (as Preferences.app does) so lsd and containermanagerd
  # create and register MobileSafari's data container on first boot.
  SAFARI_SL=$OUT/sl-safari
  export SIM_LAUNCH_HOME=$SAFARI_SL

  attempt=1
  while :; do
    rm -rf "$SAFARI_SL" "$OUT/safari.png"
    mkdir -p "$SAFARI_SL"
    t0=$(date +%s); rc=0
    "$SIM_LAUNCH" --udid "$SB_UDID" --springboard --webkit \
      --wait-for "simbridge: open completion process" \
      --alive "$SAFARI_ALIVE" \
      --screenshot "$OUT/safari.png" \
      --timeout "$SAFARI_TIMEOUT" \
      "$SAFARI_APP" > "$OUT/safari-sim-launch.out" 2>&1 || rc=$?
    echo "simaccept466: Check B sim-launch rc $rc, $(( $(date +%s) - t0 )) s (attempt $attempt)"
    cat "$OUT/safari-sim-launch.out"
    [ $rc -eq 75 ] && [ $attempt -lt 2 ] && {
      echo "simaccept466: Check B relaunched twice (rc 75), retrying once with fresh device"
      attempt=$((attempt + 1))
      continue
    }
    break
  done

  safari_log=$(find "$SAFARI_SL" -name "launch-${SAFARI_BID}.log" 2>/dev/null | head -n 1 || true)
  [ -n "$safari_log" ] && cp "$safari_log" "$OUT/safari-launch.log" || : > "$OUT/safari-launch.log"

  [ $rc -eq 0 ] \
    && grep -q "^${SAFARI_BID}: [0-9][0-9]*\$" "$OUT/safari-sim-launch.out" \
    && grep -q "^alive after " "$OUT/safari-sim-launch.out" \
    && grep -q "^terminated\$" "$OUT/safari-sim-launch.out" \
    && grep -q "^screenshot $OUT/safari.png 1206x2622\$" "$OUT/safari-sim-launch.out" \
    || fail "Check B (MobileSafari): sim-launch failed (rc $rc)"

  python3 -I "$HERE/sim_accept466.py" --check-safari-log "$OUT/safari-launch.log" --sim-launch-out "$OUT/safari-sim-launch.out" \
    || fail "Check B (MobileSafari): MobileSafari log gate failed"
  python3 -I "$HERE/sim_accept466.py" --check-png "$OUT/safari.png" --expect-size 1206x2622 \
    || fail "Check B (MobileSafari): safari.png check failed"
  echo "simaccept466: ok Check B (MobileSafari) passed"
fi

save_evidence
echo "simaccept466: ok (--only $ONLY) passed in $(( $(date +%s) - LANE_T0 )) s"
