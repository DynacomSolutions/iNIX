#!/usr/bin/env bash
set -euo pipefail

# Deterministic forced-expiry verification runner for iNIX Companion and iNIX Probe.
# Modes:
#   --offline         Run offline forced-expiry simulation using verify_layer_a_device.sh
#                     plus Swift/Python validation when available (default).
#   --device-prompt   Print the step-by-step real-device forced-expiry verification prompt.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VERIFY_SCRIPT="${SCRIPT_DIR}/verify_layer_a_device.sh"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../../.." && pwd)"
MODE="offline"

usage() {
  cat <<'EOF'
Usage: test_forced_expiry.sh [--offline | --device-prompt | -h | --help]

Modes:
  --offline         Run deterministic offline forced-expiry verification:
                    1. Validate verify_layer_a_device.sh passes when E2 > E1 and dataMarker matches.
                    2. Validate verify_layer_a_device.sh rejects changed dataMarker on renewal.
                    3. Validate verify_layer_a_device.sh rejects non-advancing expiry (E2 == E1).
                    4. Run Swift ForcedExpiryRenewalTests if swift is installed.
  --device-prompt   Print the real-device forced-expiry test prompt for an iPhone/iPad.
  -h, --help        Show this help text.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --offline)
      MODE="offline"
      shift
      ;;
    --device-prompt)
      MODE="device-prompt"
      shift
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

print_device_prompt() {
  cat <<'EOF'
# iNIX Companion Forced-Expiry Real-Device Verification Prompt

Use this checklist on a paired iPhone or iPad (iOS/iPadOS 17 or later) with a free Personal Team.

## Preconditions
1. Both signed apps are installed from the same release build: **iNIX Companion** and **iNIX Probe**.
2. Encrypted USB setup (`iNIX.inixsetup`) is imported in **iNIX Companion > Settings > USB Setup**.
3. The local loopback VPN is active and the device IPv4 address is saved in **Settings > Local tunnel**.
4. You are signed in under **Settings > Apple Account** using the same Personal Team account.
5. Check the language selector dropdown (flag icon) in both **Dashboard** and **Settings**:
   - Switch to **ไทย** and confirm all labels, badges, and buttons wrap cleanly with no clipping.
   - Switch back to **English (UK)** and confirm persistence after force-closing and reopening the app.

## Step 1: Capture Baseline (E1)
1. Open **iNIX Probe**.
2. Confirm the status badge shows `Valid` (text badge, not an unlabelled dot).
3. In the Files app, copy `Documents/inix-refresh-probe-status.json` from **iNIX Probe** to `before.json`.
4. Note the full `bundleIdentifier` as `PROBE_ID`, the `profileUUID` (`UUID_E1`), the `expirationDate` (`E1`), and the `dataMarker`.

## Step 2: Force Expiry Window (Short-Cycle Override)
1. Open **iNIX Companion > Settings > Refresh Policy**.
2. Tap **Use Layer A Test Override (6d 23h 55m = 604500s)**.
3. Disconnect USB and stop any host Wi-Fi refresh service. Keep the device-local VPN active.
4. Wait until the installed profile is at least 5 minutes old.

## Step 3: Trigger Forced-Expiry Renewal
1. Run the **Shortcuts** automation that opens `inix://refresh-all` (or tap **Refresh All Apps** on the Dashboard for an immediate manual run).
2. Confirm **iNIX Companion** displays a successful refresh banner (`Refreshed N app(s) over loopback.`).
3. If testing failure recovery: temporarily disable the Anisette server or local VPN, trigger refresh, confirm rollback status and notification alert, then re-enable connectivity and retry.

## Step 4: Verify Renewed Profile (E2) & Data Preservation
1. Reopen **iNIX Probe**.
2. Copy the updated `Documents/inix-refresh-probe-status.json` to `after.json`.
3. Run the verifier on your computer:

   bash apps/inix-companion/scripts/verify_layer_a_device.sh \
     --bundle-id "$PROBE_ID" \
     --initial-json ./before.json \
     --probe-json ./after.json \
     --threshold-seconds 604500 \
     --timeout-seconds 3600

4. Expected result: `PASS: E2 > E1 verified ... with app data preserved.`
   - `UUID_E2 != UUID_E1`
   - `E2 > E1`
   - `dataMarker` is identical to Step 1.

## Step 5: Restore Production Threshold
1. In **iNIX Companion > Settings > Refresh Policy**, tap **Use Default (24h = 86400s)**.
2. Confirm the Dashboard shows `1d 0h 0m` as the renewal threshold.
EOF
}

if [[ "${MODE}" == "device-prompt" ]]; then
  print_device_prompt
  exit 0
fi

# Deterministic offline simulation using a portable temporary directory.
WORK_BASE="$(mktemp -d "${TMPDIR:-/tmp}/inix-forced-expiry.XXXXXX")"
cleanup() {
  rm -rf "${WORK_BASE}"
}
trap cleanup EXIT

BUNDLE_ID="dev.dynacom.inix.probe"
BEFORE_JSON="${WORK_BASE}/before.json"
AFTER_OK_JSON="${WORK_BASE}/after-ok.json"
AFTER_BAD_MARKER_JSON="${WORK_BASE}/after-bad-marker.json"
AFTER_SAME_EXPIRY_JSON="${WORK_BASE}/after-same-expiry.json"

cat > "${BEFORE_JSON}" <<'JSON'
{
  "bundleIdentifier": "dev.dynacom.inix.probe",
  "creationDate": "2026-12-20T00:00:00Z",
  "dataMarker": "probe-marker-deterministic-001",
  "expirationDate": "2026-12-27T00:00:00Z",
  "profileUUID": "11111111-1111-1111-1111-111111111111",
  "recordedAt": "2026-12-20T00:05:00Z",
  "teamIdentifier": "TEAM123456"
}
JSON

cat > "${AFTER_OK_JSON}" <<'JSON'
{
  "bundleIdentifier": "dev.dynacom.inix.probe",
  "creationDate": "2026-12-20T00:06:00Z",
  "dataMarker": "probe-marker-deterministic-001",
  "expirationDate": "2026-12-27T00:06:00Z",
  "profileUUID": "22222222-2222-2222-2222-222222222222",
  "recordedAt": "2026-12-20T00:06:10Z",
  "teamIdentifier": "TEAM123456"
}
JSON

cat > "${AFTER_BAD_MARKER_JSON}" <<'JSON'
{
  "bundleIdentifier": "dev.dynacom.inix.probe",
  "creationDate": "2026-12-20T00:06:00Z",
  "dataMarker": "probe-marker-wiped-999",
  "expirationDate": "2026-12-27T00:06:00Z",
  "profileUUID": "22222222-2222-2222-2222-222222222222",
  "recordedAt": "2026-12-20T00:06:10Z",
  "teamIdentifier": "TEAM123456"
}
JSON

cat > "${AFTER_SAME_EXPIRY_JSON}" <<'JSON'
{
  "bundleIdentifier": "dev.dynacom.inix.probe",
  "creationDate": "2026-12-20T00:00:00Z",
  "dataMarker": "probe-marker-deterministic-001",
  "expirationDate": "2026-12-27T00:00:00Z",
  "profileUUID": "11111111-1111-1111-1111-111111111111",
  "recordedAt": "2026-12-20T00:06:10Z",
  "teamIdentifier": "TEAM123456"
}
JSON

echo "[1/4] Testing forced-expiry PASS case (E2 > E1, preserved dataMarker)..."
out_ok="$(bash "${VERIFY_SCRIPT}" \
  --bundle-id "${BUNDLE_ID}" \
  --initial-json "${BEFORE_JSON}" \
  --probe-json "${AFTER_OK_JSON}" \
  --threshold-seconds 604500 \
  --timeout-seconds 0 \
  --poll-interval-seconds 1)"
[[ "${out_ok}" == *"PASS: E2 > E1 verified"* ]] || {
  echo "Error: expected PASS output, got: ${out_ok}" >&2
  exit 1
}

echo "[2/4] Testing forced-expiry FAIL case (dataMarker changed)..."
rc_marker=0
out_marker="$(bash "${VERIFY_SCRIPT}" \
  --bundle-id "${BUNDLE_ID}" \
  --initial-json "${BEFORE_JSON}" \
  --probe-json "${AFTER_BAD_MARKER_JSON}" \
  --threshold-seconds 604500 \
  --timeout-seconds 0 \
  --poll-interval-seconds 1 2>&1)" || rc_marker=$?
[[ "${rc_marker}" -ne 0 && "${out_marker}" == *"dataMarker changed"* ]] || {
  echo "Error: expected dataMarker failure, got rc=${rc_marker} out=${out_marker}" >&2
  exit 1
}

echo "[3/4] Testing forced-expiry FAIL case (expiry did not advance)..."
rc_same=0
out_same="$(bash "${VERIFY_SCRIPT}" \
  --bundle-id "${BUNDLE_ID}" \
  --initial-json "${BEFORE_JSON}" \
  --probe-json "${AFTER_SAME_EXPIRY_JSON}" \
  --threshold-seconds 604500 \
  --timeout-seconds 0 \
  --poll-interval-seconds 1 2>&1)" || rc_same=$?
[[ "${rc_same}" -ne 0 && "${out_same}" == *"timed out"* ]] || {
  echo "Error: expected timeout failure when E2 == E1, got rc=${rc_same} out=${out_same}" >&2
  exit 1
}

echo "[4/5] Running Python packaging and signing self-tests..."
python3 -I "${REPO_ROOT}/scripts/ios-companion/build_companion_ipas.py" --self-test
python3 -I "${REPO_ROOT}/scripts/signing/personal_team/selftest_bootstrap.py"
python3 -I "${REPO_ROOT}/scripts/signing/personal_team/selftest_expiry_refresh.py"

echo "[5/5] Checking Swift toolchain for ForcedExpiryRenewalTests..."
if command -v swift >/dev/null 2>&1; then
  swift test --package-path "${REPO_ROOT}/apps/inix-companion" --filter ForcedExpiryRenewalTests
else
  echo "Note: swift toolchain not installed on this host; skipped Swift test execution."
fi

echo "Forced-expiry offline verification passed."
