#!/usr/bin/env bash
set -euo pipefail

# Build iNIX Parity Runner.app (arm64 macOS AppKit bundle).
# Supports:
#   - Linux cross-compile via iNIX toolchain (INIX_LLVM_BIN + INIX_MACOS_SDK, optional INIX_RCODESIGN)
#   - Native macOS compile via clang (when uname -s == Darwin)

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT_DIR="${OUT_DIR:-$APP_DIR/dist}"
VERSION="${VERSION:-1.1.0}"
BUILD_NUMBER="${BUILD_NUMBER:-1}"
BUNDLE_ID="${BUNDLE_ID:-dev.inix.parity-runner}"
DISPLAY_NAME="iNIX Parity Runner"
EXEC_NAME="iNIXParityRunner"
MIN_MACOS="${MIN_MACOS:-14.0}"

usage() {
  cat <<'EOF'
Usage: build.sh [--out <dir>] [--version <ver>] [--build <num>] [--bundle-id <id>] [--dry-run]
EOF
}

DRY_RUN=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --out) OUT_DIR="$2"; shift 2 ;;
    --version) VERSION="$2"; shift 2 ;;
    --build) BUILD_NUMBER="$2"; shift 2 ;;
    --bundle-id) BUNDLE_ID="$2"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "error: unknown argument: $1" >&2; usage; exit 2 ;;
  esac
done

WORK="$OUT_DIR/.build-work"
APP="$OUT_DIR/${DISPLAY_NAME}.app"
CONTENTS="$APP/Contents"
SOURCES=(
  "$APP_DIR/Sources/Localization.m"
  "$APP_DIR/Sources/Checks.m"
  "$APP_DIR/Sources/UpdateChecker.m"
  "$APP_DIR/Sources/ReleaseTargets.m"
  "$APP_DIR/Sources/AppDelegate.m"
  "$APP_DIR/Sources/main.m"
)

if [[ "$DRY_RUN" -eq 1 ]]; then
  echo "DRY RUN: would build ${DISPLAY_NAME}.app (${BUNDLE_ID} ${VERSION} build ${BUILD_NUMBER}) -> ${APP}"
  exit 0
fi

rm -rf "$APP" "$WORK"
mkdir -p "$CONTENTS/MacOS" "$CONTENTS/Resources" "$WORK/obj" "$WORK/module-cache"
printf 'APPL????' > "$CONTENTS/PkgInfo"

# Render Info.plist.
python3 -I - "$APP_DIR/Info.plist.in" "$CONTENTS/Info.plist" "$DISPLAY_NAME" "$EXEC_NAME" "$BUNDLE_ID" "$VERSION" "$BUILD_NUMBER" <<'PY'
import plistlib, sys
src, dst, display, exe, bid, ver, build = sys.argv[1:8]
with open(src, "rb") as fh:
    data = plistlib.load(fh)
data["CFBundleDisplayName"] = display
data["CFBundleName"] = display
data["CFBundleExecutable"] = exe
data["CFBundleIdentifier"] = bid
data["CFBundleShortVersionString"] = ver
data["CFBundleVersion"] = build
with open(dst, "wb") as fh:
    plistlib.dump(data, fh, sort_keys=True)
PY

# Copy localizations and bundled oracle fixtures.
cp -R "$APP_DIR/Resources/en-GB.lproj" "$CONTENTS/Resources/en-GB.lproj"
cp -R "$APP_DIR/Resources/th.lproj" "$CONTENTS/Resources/th.lproj"
if [[ -d "$APP_DIR/Resources/fixtures" ]]; then
  cp -R "$APP_DIR/Resources/fixtures" "$CONTENTS/Resources/fixtures"
fi
if [[ -f "$APP_DIR/Resources/release-targets.json" ]]; then
  cp "$APP_DIR/Resources/release-targets.json" "$CONTENTS/Resources/release-targets.json"
fi

# Generate deterministic multi-resolution AppIcon.icns.
python3 -I "$APP_DIR/scripts/generate_icns.py" --out "$CONTENTS/Resources/AppIcon.icns"

HOST_OS="$(uname -s)"
if [[ "$HOST_OS" == "Darwin" ]]; then
  SDK="${INIX_MACOS_SDK:-$(xcrun --sdk macosx --show-sdk-path)}"
  echo "Building natively on macOS using SDK: $SDK"
  clang \
    -arch arm64 \
    -mmacosx-version-min="$MIN_MACOS" \
    -isysroot "$SDK" \
    -fobjc-arc \
    -O2 \
    -Wall -Wextra \
    -I"$APP_DIR/Sources" \
    -framework Foundation \
    -framework AppKit \
    -framework CoreText \
    -framework Security \
    "${SOURCES[@]}" \
    -o "$CONTENTS/MacOS/$EXEC_NAME"
  chmod 0755 "$CONTENTS/MacOS/$EXEC_NAME"
  if command -v codesign >/dev/null 2>&1; then
    codesign --force --deep --sign - "$APP"
  elif [[ "${INIX_REQUIRE_SIGN:-0}" == "1" ]]; then
    echo "error: INIX_REQUIRE_SIGN=1 but codesign is not available" >&2
    exit 1
  fi
else
  LLVM_BIN="${INIX_LLVM_BIN:-}"
  SDK="${INIX_MACOS_SDK:-}"
  if [[ -z "$LLVM_BIN" || -z "$SDK" ]]; then
    echo "error: on Linux set INIX_LLVM_BIN and INIX_MACOS_SDK" >&2
    exit 1
  fi
  echo "Cross-compiling on Linux via iNIX: LLVM=$LLVM_BIN SDK=$SDK"
  OBJS=()
  for src in "${SOURCES[@]}"; do
    base="$(basename "$src" .m)"
    obj="$WORK/obj/${base}.o"
    "$LLVM_BIN/clang" \
      -target "arm64-apple-macosx${MIN_MACOS}" \
      -isysroot "$SDK" \
      -fobjc-arc \
      -fmodules \
      -fmodules-cache-path="$WORK/module-cache" \
      -O2 \
      -Wall -Wextra \
      -I"$APP_DIR/Sources" \
      -c "$src" \
      -o "$obj"
    OBJS+=("$obj")
  done

  "$LLVM_BIN/ld64.lld" \
    -arch arm64 \
    -platform_version macos "$MIN_MACOS" 27.0 \
    -syslibroot "$SDK" \
    -e _main \
    -no_adhoc_codesign \
    -framework Foundation \
    -framework AppKit \
    -framework CoreText \
    -framework Security \
    -lobjc \
    -lSystem \
    "${OBJS[@]}" \
    -o "$CONTENTS/MacOS/$EXEC_NAME"
  chmod 0755 "$CONTENTS/MacOS/$EXEC_NAME"

  if [[ -n "${INIX_RCODESIGN:-}" && -x "$INIX_RCODESIGN" ]]; then
    echo "Ad-hoc signing with rcodesign: $INIX_RCODESIGN"
    "$INIX_RCODESIGN" sign "$APP"
  elif [[ "${INIX_REQUIRE_SIGN:-0}" == "1" ]]; then
    echo "error: INIX_REQUIRE_SIGN=1 but INIX_RCODESIGN is not set or not executable" >&2
    exit 1
  else
    echo "note: INIX_RCODESIGN not set; leaving bundle unsigned"
  fi
fi

rm -rf "$WORK"
echo "Built: $APP"
