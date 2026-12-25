#!/bin/sh
# 10.INIX-744: Cargo runner (CARGO_TARGET_<TRIPLE>_RUNNER) for Apple test and example binaries built on Linux: runs them under dxrun.
#   runner.sh TRIPLE PROGRAM [ARGS...]
# aarch64-apple-darwin: scripts/darwinuser/run.sh (DXRUN, DXROOT, QEMU as there); aarch64-apple-ios-sim: scripts/darwinuser/simrun.sh,
# with SIMROOT the iOS runtime's RuntimeRoot. CARGO_APPLE_TIMEOUT bounds one binary (seconds, default 900).
# With no systemd user manager (a CI pod), scripts/ci/shims/systemd-run takes its place; the pod's own limits bound the run.
set -eu
here=$(cd "$(dirname "$0")" && pwd); repo=$(dirname "$(dirname "$here")")
t=$1; shift
need() { [ -n "$(eval echo "\${$1:-}")" ] || { echo "cargo-apple: $1 is not set; $t binaries run under dxrun (10.INIX-741 dxrun component); build with 'cargo test --no-run' without it" >&2; exit 2; }; }
systemd-run --user --scope -q true >/dev/null 2>&1 || PATH=$repo/scripts/ci/shims:$PATH
case "$t" in
  aarch64-apple-darwin) need DXRUN; need DXROOT; exec sh "$repo/scripts/darwinuser/run.sh" "${CARGO_APPLE_TIMEOUT:-900}" "$@" ;;
  aarch64-apple-ios-sim) need DXRUN; need DXROOT; need SIMROOT
    exec sh "$repo/scripts/darwinuser/simrun.sh" "${CARGO_APPLE_TIMEOUT:-900}" "$@" ;;
  x86_64-apple-darwin) echo "cargo-apple: x86_64 macOS is not supported: iNIX makes arm64 macOS apps only (use aarch64-apple-darwin)" >&2; exit 2 ;;   # 10.INIX-919
  aarch64-apple-ios) echo "cargo-apple: iOS device binaries do not run here; test on aarch64-apple-ios-sim, or use cargo test --no-run" >&2; exit 2 ;;
  *) echo "cargo-apple: unknown triple $t" >&2; exit 2 ;;
esac
