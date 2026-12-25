#!/bin/bash
# 10.INIX-753: the Mac side of examples/cargo-apple-probe/tests/keychain.rs alone, each test on its own with a time bound and its output
# shown (mac_oracle.sh runs the whole probe and prints at the end). Dispatch:
#   gh workflow run xctest-oracle.yml -f ref=<branch> -f script=scripts/darwinuser/oracle753-probe.sh
set -u
repo=$(cd "$(dirname "$0")/../.." && pwd)
work=${RUNNER_TEMP:-/tmp}/cargo-apple-oracle; mkdir -p "$work"
export RUSTUP_HOME=$work/rustup CARGO_HOME=$work/cargo CARGO_TARGET_DIR=$work/target PATH=$work/cargo/bin:$PATH
if ! command -v cargo >/dev/null || ! cargo --version | grep -q '^cargo 1\.99\.0'; then
  curl -fsSL -o "$work/rustup-init" https://static.rust-lang.org/rustup/archive/1.29.3/aarch64-apple-darwin/rustup-init
  echo "63752a1919a3a4793173ec70f8f212621a7ce38ba6a246095984482f4de20f9f  $work/rustup-init" | shasum -a 256 -c - || exit 1
  chmod +x "$work/rustup-init"
  "$work/rustup-init" -y --no-modify-path --profile minimal --default-toolchain 1.99.0 --target aarch64-apple-darwin > /dev/null
fi
sw_vers; cargo --version; launchctl managername
cd "$repo/examples/cargo-apple-probe"
# perl's alarm bounds each run (macOS has no timeout(1)); an alarm kill shows as exit 142
bounded() { perl -e 'alarm shift; exec @ARGV' "$@"; }
bounded 600 cargo test --locked --target aarch64-apple-darwin --test keychain --no-run 2>&1 | tail -n 3
for t in keychain_user_has_a_login_keychain keychain_security_tool keychain_lifecycle_of_a_new_keychain; do
  echo "== $t"
  bounded 120 cargo test --locked --target aarch64-apple-darwin --test keychain -- --exact "$t" --nocapture 2>&1 | grep -v '^\s*Finished\|^\s*Running'
  echo "== $t exit ${PIPESTATUS[0]}"
done
