#!/usr/bin/env bash
set -euo pipefail

# Layer A real-device short-cycle auto-refresh verification script.
# Configures refresh_before_expiry=604500 (6d 23h 55m), records initial E1 from
# InixRefreshProbe, and polls until E2 > E1 within 1 hour with app data intact.

BUNDLE_ID="dev.dynacom.inix.probe"
THRESHOLD_SECONDS=604500
TIMEOUT_SECONDS=3600
POLL_INTERVAL_SECONDS=30
PROBE_JSON=""
INITIAL_JSON=""
UDID=""
ANISETTED_URL=""

usage() {
  cat <<'EOF'
Usage: verify_layer_a_device.sh --probe-json PATH [options]

Options:
  --probe-json PATH           Path to the JSON status file read from the device
                              (Documents/inix-refresh-probe-status.json).
  --initial-json PATH         Optional baseline JSON snapshot holding E1.
                              When omitted, the script captures E1 from the first read.
  --bundle-id ID              Probe bundle identifier (default: dev.dynacom.inix.probe).
  --udid UDID                 Optional target device UDID for logging.
  --anisette-url URL          Optional self-hosted Anisette URL used by the device.
  --threshold-seconds N       Expected refresh_before_expiry threshold (default: 604500).
  --timeout-seconds N         Max wait window in seconds (default: 3600).
  --poll-interval-seconds N   Poll interval in seconds (default: 30).
  -h, --help                  Show this help text.

Example:
  ./verify_layer_a_device.sh \
    --probe-json ./probe-status.json \
    --threshold-seconds 604500 \
    --timeout-seconds 3600
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --probe-json)
      PROBE_JSON="${2:-}"
      shift 2
      ;;
    --initial-json)
      INITIAL_JSON="${2:-}"
      shift 2
      ;;
    --bundle-id)
      BUNDLE_ID="${2:-}"
      shift 2
      ;;
    --udid)
      UDID="${2:-}"
      shift 2
      ;;
    --anisette-url)
      ANISETTED_URL="${2:-}"
      shift 2
      ;;
    --threshold-seconds)
      THRESHOLD_SECONDS="${2:-}"
      shift 2
      ;;
    --timeout-seconds)
      TIMEOUT_SECONDS="${2:-}"
      shift 2
      ;;
    --poll-interval-seconds)
      POLL_INTERVAL_SECONDS="${2:-}"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Error: unknown option '$1'" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [[ -z "${PROBE_JSON}" ]]; then
  echo "Error: --probe-json is required" >&2
  usage >&2
  exit 2
fi

if [[ "${THRESHOLD_SECONDS}" -ne 604500 ]]; then
  echo "Warning: Layer A short-cycle verification expects --threshold-seconds 604500 (got ${THRESHOLD_SECONDS})." >&2
fi

read_probe_fields() {
  local json_path="$1"
  python3 - "$json_path" <<'PY'
import datetime
import json
import sys

with open(sys.argv[1], "r", encoding="utf-8") as fh:
    data = json.load(fh)

exp_raw = data["expirationDate"]
exp_dt = datetime.datetime.fromisoformat(exp_raw.replace("Z", "+00:00"))
print(data.get("bundleIdentifier", ""))
print(data.get("profileUUID", ""))
print(exp_raw)
print(int(exp_dt.timestamp()))
print(data.get("dataMarker", ""))
PY
}

baseline_path="${INITIAL_JSON:-$PROBE_JSON}"
if [[ ! -f "${baseline_path}" ]]; then
  echo "Error: baseline JSON not found: ${baseline_path}" >&2
  exit 1
fi

mapfile -t BASE < <(read_probe_fields "${baseline_path}")
BASE_BUNDLE="${BASE[0]}"
BASE_UUID="${BASE[1]}"
BASE_EXP_RAW="${BASE[2]}"
BASE_EXP_EPOCH="${BASE[3]}"
BASE_MARKER="${BASE[4]}"

if [[ "${BASE_BUNDLE}" != "${BUNDLE_ID}" ]]; then
  echo "Error: bundle mismatch (expected '${BUNDLE_ID}', got '${BASE_BUNDLE}')" >&2
  exit 1
fi

echo "Layer A baseline captured:"
echo "  bundleId:   ${BASE_BUNDLE}"
if [[ -n "${UDID}" ]]; then
  echo "  deviceUDID: ${UDID}"
fi
if [[ -n "${ANISETTED_URL}" ]]; then
  echo "  anisette:   ${ANISETTED_URL}"
fi
echo "  threshold:  ${THRESHOLD_SECONDS}s (6d 23h 55m)"
echo "  uuid E1:    ${BASE_UUID}"
echo "  expiry E1:  ${BASE_EXP_RAW} (${BASE_EXP_EPOCH})"
echo "  dataMarker: ${BASE_MARKER}"
echo ""
echo "Ensure USB and any host Wi-Fi refresh server are disconnected during the refresh window."
echo "Waiting up to ${TIMEOUT_SECONDS}s (polling every ${POLL_INTERVAL_SECONDS}s) for E2 > E1..."

start_epoch="$(date +%s)"
deadline_epoch="$((start_epoch + TIMEOUT_SECONDS))"

while true; do
  now_epoch="$(date +%s)"
  if [[ -f "${PROBE_JSON}" ]]; then
    mapfile -t CUR < <(read_probe_fields "${PROBE_JSON}")
    cur_bundle="${CUR[0]}"
    cur_uuid="${CUR[1]}"
    cur_exp_raw="${CUR[2]}"
    cur_exp_epoch="${CUR[3]}"
    cur_marker="${CUR[4]}"

    if [[ "${cur_bundle}" == "${BUNDLE_ID}" && "${cur_exp_epoch}" -gt "${BASE_EXP_EPOCH}" ]]; then
      if [[ -n "${BASE_MARKER}" && "${cur_marker}" != "${BASE_MARKER}" ]]; then
        echo "FAIL: expiry renewed (${cur_exp_raw}) but dataMarker changed ('${BASE_MARKER}' -> '${cur_marker}')" >&2
        exit 1
      fi
      elapsed="$((now_epoch - start_epoch))"
      echo "PASS: E2 > E1 verified after ${elapsed}s with app data preserved."
      echo "  uuid E2:    ${cur_uuid}"
      echo "  expiry E2:  ${cur_exp_raw} (${cur_exp_epoch})"
      echo "  dataMarker: ${cur_marker}"
      exit 0
    fi
  fi

  if [[ "${now_epoch}" -ge "${deadline_epoch}" ]]; then
    echo "FAIL: timed out after ${TIMEOUT_SECONDS}s waiting for E2 > E1 (${BASE_EXP_RAW})." >&2
    exit 1
  fi

  sleep "${POLL_INTERVAL_SECONDS}"
done
