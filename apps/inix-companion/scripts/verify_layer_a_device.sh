#!/usr/bin/env bash
set -euo pipefail

# Layer A real-device short-cycle auto-refresh verification script.
# Configures refresh_before_expiry=604500 (6d 23h 55m), records initial E1 from
# InixRefreshProbe, and polls until E2 > E1 within 1 hour with app data intact.

BUNDLE_ID="dev.dynacom.inix.probe"
THRESHOLD_SECONDS="604500"
TIMEOUT_SECONDS="3600"
POLL_INTERVAL_SECONDS="30"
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

require_uint() {
  local name="$1"
  local value="$2"
  if [[ ! "${value}" =~ ^[0-9]+$ ]]; then
    echo "Error: ${name} must be a non-negative integer (got '${value}')" >&2
    exit 2
  fi
}

require_no_control_chars() {
  local name="$1"
  local value="$2"
  if [[ "${value}" =~ [[:cntrl:]] ]]; then
    echo "Error: ${name} must not contain control characters" >&2
    exit 2
  fi
}

require_bundle_id() {
  local value="$1"
  if [[ ${#value} -gt 255 || ! "${value}" =~ ^[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$ ]]; then
    echo "Error: --bundle-id must be a valid reverse-DNS identifier (got '${value}')" >&2
    exit 2
  fi
}

require_arg_value() {
  local flag="$1"
  if [[ $# -lt 2 ]]; then
    echo "Error: ${flag} requires a value" >&2
    usage >&2
    exit 2
  fi
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --probe-json)
      require_arg_value "$@"
      PROBE_JSON="$2"
      shift 2
      ;;
    --initial-json)
      require_arg_value "$@"
      INITIAL_JSON="$2"
      shift 2
      ;;
    --bundle-id)
      require_arg_value "$@"
      BUNDLE_ID="$2"
      shift 2
      ;;
    --udid)
      require_arg_value "$@"
      UDID="$2"
      shift 2
      ;;
    --anisette-url)
      require_arg_value "$@"
      ANISETTED_URL="$2"
      shift 2
      ;;
    --threshold-seconds)
      require_arg_value "$@"
      THRESHOLD_SECONDS="$2"
      shift 2
      ;;
    --timeout-seconds)
      require_arg_value "$@"
      TIMEOUT_SECONDS="$2"
      shift 2
      ;;
    --poll-interval-seconds|--poll-interval)
      require_arg_value "$@"
      POLL_INTERVAL_SECONDS="$2"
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

require_uint_range() {
  local name="$1"
  local value="$2"
  local min_val="$3"
  local max_val="$4"
  require_uint "${name}" "${value}"
  # Bash arithmetic wraps at the machine word size. Check the decimal length
  # first, including leading zeros, before evaluating any user-supplied digits.
  if (( ${#value} > 7 )); then
    echo "Error: ${name} must contain at most 7 digits" >&2
    exit 2
  fi
  # Force base-10 arithmetic so leading zeros (e.g. 08) are not parsed as octal.
  local num=$((10#${value}))
  if (( num < min_val || num > max_val )); then
    echo "Error: ${name} must be between ${min_val} and ${max_val} (got '${value}')" >&2
    exit 2
  fi
}

require_uint_range "--threshold-seconds" "${THRESHOLD_SECONDS}" 0 604800
require_uint_range "--timeout-seconds" "${TIMEOUT_SECONDS}" 0 604800
require_uint_range "--poll-interval-seconds" "${POLL_INTERVAL_SECONDS}" 1 86400
THRESHOLD_SECONDS="$((10#${THRESHOLD_SECONDS}))"
TIMEOUT_SECONDS="$((10#${TIMEOUT_SECONDS}))"
POLL_INTERVAL_SECONDS="$((10#${POLL_INTERVAL_SECONDS}))"
require_bundle_id "${BUNDLE_ID}"
require_no_control_chars "--probe-json" "${PROBE_JSON}"
require_no_control_chars "--initial-json" "${INITIAL_JSON}"
require_no_control_chars "--udid" "${UDID}"
require_no_control_chars "--anisette-url" "${ANISETTED_URL}"

if [[ "${THRESHOLD_SECONDS}" -ne 604500 ]]; then
  echo "Warning: Layer A short-cycle verification expects --threshold-seconds 604500 (got ${THRESHOLD_SECONDS})." >&2
fi

# Emit 5 NUL-delimited fields:
#   bundleIdentifier, profileUUID, expirationDate, expirationEpoch, dataMarker
# Uses `python3 -I` so cwd modules cannot shadow stdlib imports.
read_probe_fields_nul() {
  local json_path="$1"
  python3 -I - "$json_path" <<'PY'
import datetime
import json
import sys

def fail(msg: str) -> None:
    print(f"Error: {msg}", file=sys.stderr)
    sys.exit(1)

def clean_str(data: dict, key: str, required: bool = False) -> str:
    value = data.get(key, "")
    if value is None:
        value = ""
    if not isinstance(value, str):
        fail(f"field '{key}' must be a string")
    if required and not value:
        fail(f"field '{key}' is required and must be non-empty")
    for ch in value:
        code = ord(ch)
        if code < 0x20 or code == 0x7F:
            fail(f"field '{key}' contains forbidden control character")
    return value

try:
    with open(sys.argv[1], "r", encoding="utf-8") as fh:
        data = json.load(fh)
except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
    fail(f"could not decode probe JSON '{sys.argv[1]}': {exc}")

if not isinstance(data, dict):
    fail("probe JSON root must be an object")

bundle_id = clean_str(data, "bundleIdentifier", required=True)
profile_uuid = clean_str(data, "profileUUID", required=False)
exp_raw = clean_str(data, "expirationDate", required=True)
data_marker = clean_str(data, "dataMarker", required=False)

try:
    exp_dt = datetime.datetime.fromisoformat(exp_raw.replace("Z", "+00:00"))
except ValueError as exc:
    fail(f"invalid ISO8601 expirationDate '{exp_raw}': {exc}")

if exp_dt.tzinfo is None:
    exp_dt = exp_dt.replace(tzinfo=datetime.timezone.utc)

exp_epoch = int(exp_dt.timestamp())
if exp_epoch < 0:
    fail(f"expirationDate epoch must be non-negative (got {exp_epoch})")

fields = [bundle_id, profile_uuid, exp_raw, str(exp_epoch), data_marker]
sys.stdout.write("\0".join(fields) + "\0")
PY
}

parse_probe_file() {
  local json_path="$1"
  local -a parsed=()
  local field=""
  local fd=""
  local pid=""

  exec {fd}< <(read_probe_fields_nul "${json_path}")
  pid=$!
  while IFS= read -r -d '' field <&"${fd}"; do
    parsed+=("${field}")
  done
  exec {fd}<&-

  if ! wait "${pid}"; then
    return 1
  fi

  if [[ ${#parsed[@]} -ne 5 ]]; then
    echo "Error: expected 5 fields from probe JSON '${json_path}', got ${#parsed[@]}" >&2
    return 1
  fi

  PARSED_BUNDLE="${parsed[0]}"
  PARSED_UUID="${parsed[1]}"
  PARSED_EXP_RAW="${parsed[2]}"
  PARSED_EXP_EPOCH="${parsed[3]}"
  PARSED_MARKER="${parsed[4]}"

  if [[ ! "${PARSED_EXP_EPOCH}" =~ ^[0-9]+$ ]]; then
    echo "Error: parsed expirationEpoch is not a valid non-negative integer" >&2
    return 1
  fi

  return 0
}

baseline_path="${INITIAL_JSON:-$PROBE_JSON}"
if [[ ! -f "${baseline_path}" ]]; then
  echo "Error: baseline JSON not found: ${baseline_path}" >&2
  exit 1
fi

PARSED_BUNDLE=""
PARSED_UUID=""
PARSED_EXP_RAW=""
PARSED_EXP_EPOCH=""
PARSED_MARKER=""

if ! parse_probe_file "${baseline_path}"; then
  echo "Error: failed to read baseline JSON: ${baseline_path}" >&2
  exit 1
fi

BASE_BUNDLE="${PARSED_BUNDLE}"
BASE_UUID="${PARSED_UUID}"
BASE_EXP_RAW="${PARSED_EXP_RAW}"
BASE_EXP_EPOCH="${PARSED_EXP_EPOCH}"
BASE_MARKER="${PARSED_MARKER}"

require_uint "baseline expirationEpoch" "${BASE_EXP_EPOCH}"

if [[ "${BASE_BUNDLE}" != "${BUNDLE_ID}" ]]; then
  echo "Error: bundle mismatch (expected '${BUNDLE_ID}', got '${BASE_BUNDLE}')" >&2
  exit 1
fi

if [[ -z "${BASE_MARKER}" ]]; then
  echo "Error: baseline dataMarker is empty; refusing to skip app data preservation check" >&2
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
require_uint "start_epoch" "${start_epoch}"
deadline_epoch="$((10#${start_epoch} + 10#${TIMEOUT_SECONDS}))"

while true; do
  now_epoch="$(date +%s)"
  require_uint "now_epoch" "${now_epoch}"

  if [[ -f "${PROBE_JSON}" ]]; then
    if parse_probe_file "${PROBE_JSON}"; then
      cur_bundle="${PARSED_BUNDLE}"
      cur_uuid="${PARSED_UUID}"
      cur_exp_raw="${PARSED_EXP_RAW}"
      cur_exp_epoch="${PARSED_EXP_EPOCH}"
      cur_marker="${PARSED_MARKER}"

      if [[ "${cur_bundle}" == "${BUNDLE_ID}" ]] && (( 10#${cur_exp_epoch} > 10#${BASE_EXP_EPOCH} )); then
        if [[ "${cur_marker}" != "${BASE_MARKER}" ]]; then
          echo "FAIL: expiry renewed (${cur_exp_raw}) but dataMarker changed ('${BASE_MARKER}' -> '${cur_marker}')" >&2
          exit 1
        fi
        elapsed="$((10#${now_epoch} - 10#${start_epoch}))"
        echo "PASS: E2 > E1 verified after ${elapsed}s with app data preserved."
        echo "  uuid E2:    ${cur_uuid}"
        echo "  expiry E2:  ${cur_exp_raw} (${cur_exp_epoch})"
        echo "  dataMarker: ${cur_marker}"
        exit 0
      fi
    else
      echo "Warning: transient or malformed probe JSON at '${PROBE_JSON}'; retrying..." >&2
    fi
  fi

  if (( 10#${now_epoch} >= deadline_epoch )); then
    echo "FAIL: timed out after ${TIMEOUT_SECONDS}s waiting for E2 > E1 (${BASE_EXP_RAW})." >&2
    exit 1
  fi

  sleep "${POLL_INTERVAL_SECONDS}"
done
