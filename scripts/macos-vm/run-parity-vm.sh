#!/usr/bin/env bash
set -euo pipefail

# One-command isolated macOS ARM64 VM bootstrap for iNIX Parity Runner.
# Uses Tart (Apple Virtualization.framework native ARM64 VM).
# Supports:
#   --gui         Boot the VM with a GUI window so you can double-click iNIX Parity Runner.app
#   --headless    Boot the VM headlessly, run iNIXParityRunner --headless via tart exec, extract reports
#   --self-test   Offline validation mode (runs cleanly on Linux without Tart or macOS)

IMAGE="${INIX_VM_IMAGE:-ghcr.io/cirruslabs/macos-sequoia-base:latest}"
VM_PREFIX="inix-parity"
MODE="headless"
APP_PATH=""
TARGET_PATH=""
REPORT_DIR="./inix-parity-reports"
KEEP_VM=0
LANG_CODE="en-GB"

usage() {
  cat <<'EOF'
Usage: run-parity-vm.sh [options]

Options:
  --image <ref>       Tart base VM image or local golden VM name
                      (default: ghcr.io/cirruslabs/macos-sequoia-base:latest)
  --app <path>        Path to iNIX Parity Runner.app to mount read-only
  --target <path>     Optional .app / .dmg / .pkg artifact directory or file to mount read-only
  --report-dir <dir>  Local directory to copy exported JSON/HTML reports into (default: ./inix-parity-reports)
  --lang <en-GB|th>   Language code for report/UI (default: en-GB)
  --gui               Open the VM window for double-click interactive testing
  --headless          Run iNIXParityRunner --headless via tart exec and pull reports (default)
  --keep-vm           Keep the ephemeral Tart clone after exit for inspection
  --self-test         Run offline script validation (safe on Linux CI)
  -h, --help          Show this help text
EOF
}

run_self_test() {
  local script_path="${BASH_SOURCE[0]}"
  echo "Running offline self-test for $script_path"
  bash -n "$script_path"
  if command -v shellcheck >/dev/null 2>&1; then
    shellcheck -S warning "$script_path"
    echo "OK: shellcheck passed"
  else
    echo "note: shellcheck not installed; bash -n syntax check passed"
  fi
  # Validate help output
  usage >/dev/null
  # Validate argument parsing rejects invalid --lang
  if bash "$script_path" --lang invalid-xx >/dev/null 2>&1; then
    echo "ERROR: invalid --lang was not rejected" >&2
    exit 1
  fi
  # Validate argument parsing rejects unknown flag
  if bash "$script_path" --does-not-exist >/dev/null 2>&1; then
    echo "ERROR: unknown flag was not rejected" >&2
    exit 1
  fi
  echo "OK: run-parity-vm.sh self-test passed"
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --image) IMAGE="$2"; shift 2 ;;
    --app) APP_PATH="$2"; shift 2 ;;
    --target) TARGET_PATH="$2"; shift 2 ;;
    --report-dir) REPORT_DIR="$2"; shift 2 ;;
    --lang) LANG_CODE="$2"; shift 2 ;;
    --gui) MODE="gui"; shift ;;
    --headless) MODE="headless"; shift ;;
    --keep-vm) KEEP_VM=1; shift ;;
    --self-test) run_self_test; exit 0 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "error: unknown argument: $1" >&2; usage; exit 2 ;;
  esac
done

case "$LANG_CODE" in
  en-GB|th) ;;
  *) echo "error: --lang must be en-GB or th, got '$LANG_CODE'" >&2; exit 2 ;;
esac

if [[ "$(uname -s)" != "Darwin" || "$(uname -m)" != "arm64" ]]; then
  echo "error: Tart requires an Apple Silicon macOS host (got $(uname -s)/$(uname -m))." >&2
  echo "Use --self-test on Linux CI." >&2
  exit 1
fi

if ! command -v tart >/dev/null 2>&1; then
  echo "error: tart not found. Install via: brew install cirruslabs/cli/tart" >&2
  exit 1
fi

if [[ -z "$APP_PATH" || ! -d "$APP_PATH" ]]; then
  echo "error: --app must point to an existing 'iNIX Parity Runner.app' bundle." >&2
  exit 2
fi

APP_ABS="$(cd "$(dirname "$APP_PATH")" && pwd)/$(basename "$APP_PATH")"
APP_PARENT="$(dirname "$APP_ABS")"
APP_NAME="$(basename "$APP_ABS")"
mkdir -p "$REPORT_DIR"
REPORT_ABS="$(cd "$REPORT_DIR" && pwd)"

VM_NAME="${VM_PREFIX}-$(date +%Y%m%d-%H%M%S)-$$"
VM_PID=""

cleanup() {
  local rc=$?
  if [[ -n "$VM_PID" ]] && kill -0 "$VM_PID" >/dev/null 2>&1; then
    echo "Stopping VM $VM_NAME..."
    tart stop "$VM_NAME" >/dev/null 2>&1 || true
    wait "$VM_PID" >/dev/null 2>&1 || true
  fi
  if [[ "$KEEP_VM" -eq 0 ]]; then
    echo "Deleting ephemeral VM clone $VM_NAME..."
    tart delete "$VM_NAME" >/dev/null 2>&1 || true
  else
    echo "Keeping VM clone $VM_NAME (--keep-vm)"
  fi
  exit "$rc"
}
trap cleanup EXIT INT TERM

echo "Cloning isolated ARM64 VM '$VM_NAME' from '$IMAGE'..."
tart clone "$IMAGE" "$VM_NAME"

MOUNT_ARGS=(
  "--dir=inix-parity:${APP_PARENT}:ro"
  "--dir=inix-reports:${REPORT_ABS}"
)
TARGET_GUEST_ARG=""
if [[ -n "$TARGET_PATH" ]]; then
  if [[ ! -e "$TARGET_PATH" ]]; then
    echo "error: --target path does not exist: $TARGET_PATH" >&2
    exit 2
  fi
  TARGET_ABS="$(cd "$(dirname "$TARGET_PATH")" && pwd)/$(basename "$TARGET_PATH")"
  TARGET_PARENT="$(dirname "$TARGET_ABS")"
  TARGET_NAME="$(basename "$TARGET_ABS")"
  MOUNT_ARGS+=("--dir=inix-target:${TARGET_PARENT}:ro")
  TARGET_GUEST_ARG="/Volumes/My Shared Files/inix-target/${TARGET_NAME}"
fi

if [[ "$MODE" == "gui" ]]; then
  echo "Launching VM in GUI mode."
  echo "Inside the VM, open /Volumes/My Shared Files/inix-parity/ and double-click '${APP_NAME}'."
  tart run "${MOUNT_ARGS[@]}" "$VM_NAME"
  exit 0
fi

echo "Starting VM '$VM_NAME' headlessly..."
tart run --no-graphics "${MOUNT_ARGS[@]}" "$VM_NAME" &
VM_PID=$!

echo "Waiting for VM guest agent..."
for _ in $(seq 1 60); do
  if tart exec "$VM_NAME" /usr/bin/true >/dev/null 2>&1; then
    break
  fi
  sleep 2
done

GUEST_EXEC="/Volumes/My Shared Files/inix-parity/${APP_NAME}/Contents/MacOS/iNIXParityRunner"
GUEST_OUT="/Volumes/My Shared Files/inix-reports"

EXEC_ARGS=(--headless --output "$GUEST_OUT" --lang "$LANG_CODE")
if [[ -n "$TARGET_GUEST_ARG" ]]; then
  EXEC_ARGS+=(--target "$TARGET_GUEST_ARG")
fi

echo "Running iNIX Parity Runner headlessly inside VM..."
tart exec "$VM_NAME" "$GUEST_EXEC" "${EXEC_ARGS[@]}"
echo "Reports saved to: $REPORT_ABS"
