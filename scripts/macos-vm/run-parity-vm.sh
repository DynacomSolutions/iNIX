#!/usr/bin/env bash
set -euo pipefail

# One-command isolated macOS ARM64 VM bootstrap for iNIX Parity Runner.
# Uses Tart (Apple Virtualization.framework native ARM64 VM).
# Supports:
#   --gui         Boot the VM with a GUI window so you can double-click iNIX Parity Runner.app
#   --headless    Boot the VM headlessly, run iNIXParityRunner --headless via tart exec, extract reports
#   --self-test   Offline validation mode (runs cleanly on Linux without Tart or macOS)

IMAGE="${INIX_VM_IMAGE:-ghcr.io/cirruslabs/macos-sequoia-base@sha256:9221c8e58f8c16d20571fd17ea6ede7655cfb0256a9a5efc947bf81280949738}"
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
                      (default: ghcr.io/cirruslabs/macos-sequoia-base@sha256:9221c8e58f8c16d20571fd17ea6ede7655cfb0256a9a5efc947bf81280949738)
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
  # Validate argument parsing rejects missing option value cleanly
  local missing_err
  if missing_err="$(bash "$script_path" --lang 2>&1)"; then
    echo "ERROR: missing --lang value was not rejected" >&2
    exit 1
  fi
  if [[ "$missing_err" == *"unbound variable"* ]]; then
    echo "ERROR: missing --lang value produced unbound variable: $missing_err" >&2
    exit 1
  fi
  echo "OK: run-parity-vm.sh self-test passed"
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --image) IMAGE="${2:?error: --image requires a value}"; shift 2 ;;
    --app) APP_PATH="${2:?error: --app requires a value}"; shift 2 ;;
    --target) TARGET_PATH="${2:?error: --target requires a value}"; shift 2 ;;
    --report-dir) REPORT_DIR="${2:?error: --report-dir requires a value}"; shift 2 ;;
    --lang) LANG_CODE="${2:?error: --lang requires a value}"; shift 2 ;;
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
APP_NAME="$(basename "$APP_ABS")"
mkdir -p "$REPORT_DIR"
REPORT_ABS="$(cd "$REPORT_DIR" && pwd)"

STAGE_APP=""
STAGE_TARGET=""
STAGE_REPORTS=""
VM_NAME="${VM_PREFIX}-$(date +%Y%m%d-%H%M%S)-$$"
VM_PID=""
VM_CLONED=0

copy_staged_reports() {
  local src_dir="$1"
  local dst_dir="$2"
  [[ -n "$src_dir" && -d "$src_dir" ]] || return 0
  local f base copied=0
  shopt -s nullglob
  for f in "$src_dir"/*; do
    base="$(basename "$f")"
    if [[ -L "$f" ]]; then
      echo "warning: refusing symlink in VM report output: $base" >&2
      continue
    fi
    if [[ ! -f "$f" ]]; then
      continue
    fi
    case "$base" in
      *.json|*.html|*.txt) ;;
      *)
        echo "warning: skipping unexpected file type in VM report output: $base" >&2
        continue
        ;;
    esac
    if [[ -L "$dst_dir/$base" ]]; then
      echo "warning: refusing to overwrite symlink in report dir: $base" >&2
      continue
    fi
    cp -p -- "$f" "$dst_dir/$base"
    copied=$((copied + 1))
  done
  shopt -u nullglob
  if [[ "$copied" -gt 0 ]]; then
    echo "Copied $copied report file(s) to: $dst_dir"
  fi
}

cleanup() {
  local rc=$?
  if [[ -n "$VM_PID" ]] && kill -0 "$VM_PID" >/dev/null 2>&1; then
    echo "Stopping VM $VM_NAME..."
    if ! tart stop "$VM_NAME" >/dev/null 2>&1; then
      echo "warning: tart stop failed for $VM_NAME" >&2
    fi
    wait "$VM_PID" >/dev/null 2>&1 || true
  fi
  if [[ -n "$STAGE_REPORTS" && -d "$STAGE_REPORTS" ]]; then
    copy_staged_reports "$STAGE_REPORTS" "$REPORT_ABS" || echo "warning: failed to copy report files from staging directory" >&2
  fi
  if [[ "$VM_CLONED" -eq 1 ]]; then
    if [[ "$KEEP_VM" -eq 0 ]]; then
      echo "Deleting ephemeral VM clone $VM_NAME..."
      if ! tart delete "$VM_NAME" >/dev/null 2>&1; then
        echo "warning: failed to delete ephemeral VM clone $VM_NAME" >&2
      fi
    else
      echo "Keeping VM clone $VM_NAME (--keep-vm)"
    fi
  fi
  if [[ -n "$STAGE_APP" && -d "$STAGE_APP" ]]; then
    rm -rf -- "$STAGE_APP"
  fi
  if [[ -n "$STAGE_TARGET" && -d "$STAGE_TARGET" ]]; then
    rm -rf -- "$STAGE_TARGET"
  fi
  if [[ -n "$STAGE_REPORTS" && -d "$STAGE_REPORTS" ]]; then
    rm -rf -- "$STAGE_REPORTS"
  fi
  exit "$rc"
}
trap cleanup EXIT INT TERM

stage_artifact() {
  local src="$1"
  local dst="$2"
  if command -v ditto >/dev/null 2>&1; then
    ditto "$src" "$dst"
  else
    cp -R -- "$src" "$dst"
  fi
}

STAGE_APP="$(mktemp -d "${TMPDIR:-/tmp}/inix-parity-app.XXXXXX")"
STAGE_REPORTS="$(mktemp -d "${TMPDIR:-/tmp}/inix-parity-reports.XXXXXX")"
stage_artifact "$APP_ABS" "$STAGE_APP/$APP_NAME"

MOUNT_ARGS=(
  "--dir=inix-parity:${STAGE_APP}:ro"
  "--dir=inix-reports:${STAGE_REPORTS}"
)
TARGET_GUEST_ARG=""
if [[ -n "$TARGET_PATH" ]]; then
  if [[ ! -e "$TARGET_PATH" ]]; then
    echo "error: --target path does not exist: $TARGET_PATH" >&2
    exit 2
  fi
  TARGET_ABS="$(cd "$(dirname "$TARGET_PATH")" && pwd)/$(basename "$TARGET_PATH")"
  TARGET_NAME="$(basename "$TARGET_ABS")"
  STAGE_TARGET="$(mktemp -d "${TMPDIR:-/tmp}/inix-parity-target.XXXXXX")"
  stage_artifact "$TARGET_ABS" "$STAGE_TARGET/$TARGET_NAME"
  MOUNT_ARGS+=("--dir=inix-target:${STAGE_TARGET}:ro")
  TARGET_GUEST_ARG="/Volumes/My Shared Files/inix-target/${TARGET_NAME}"
fi

echo "Cloning isolated ARM64 VM '$VM_NAME' from '$IMAGE'..."
tart clone "$IMAGE" "$VM_NAME"
VM_CLONED=1

if [[ "$MODE" == "gui" ]]; then
  echo "Launching VM in GUI mode."
  echo "Inside the VM, run:"
  if [[ -n "$TARGET_GUEST_ARG" ]]; then
    echo "  open -a '/Volumes/My Shared Files/inix-parity/${APP_NAME}' --args --lang '${LANG_CODE}' --target '${TARGET_GUEST_ARG}'"
  else
    echo "  open -a '/Volumes/My Shared Files/inix-parity/${APP_NAME}' --args --lang '${LANG_CODE}'"
  fi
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
