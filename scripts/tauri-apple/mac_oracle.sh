#!/bin/bash
# 10.INIX-745: the Mac side of the Tauri .app lane. Builds examples/tauri-apple-probe with the stock tauri-cli (same version as the Linux
# build, from crates.io, unpatched) for aarch64-apple-darwin, ad hoc signed (APPLE_SIGNING_IDENTITY=-, as the
# consumer release jobs do before their own signing step), and prints scripts/tauri-apple/compare.py manifests of both bundles between
# markers (artifacts do not register on the Mac runners), with codesign's own view of them.
# Dispatch: gh workflow run xctest-oracle.yml -f ref=<branch> -f runner=xcode27 -f script=scripts/tauri-apple/mac_oracle.sh
# The JSON between the markers is examples/tauri-apple-probe/mac-oracle.json.
set -euo pipefail
repo=$(cd "$(dirname "$0")/../.." && pwd)
TAURI_CLI=${TAURI_CLI:-2.12.4}
work=${RUNNER_TEMP:-${TMPDIR:-/tmp}}/tauri-apple-oracle; mkdir -p "$work"
export RUSTUP_HOME=$work/rustup CARGO_HOME=$work/cargo CARGO_TARGET_DIR=$work/target PATH=$work/cargo/bin:$PATH
if ! command -v cargo >/dev/null || ! cargo --version | grep -q '^cargo 1\.99\.0'; then
  curl -fsSL -o "$work/rustup-init" https://static.rust-lang.org/rustup/archive/1.29.3/aarch64-apple-darwin/rustup-init
  echo "63752a1919a3a4793173ec70f8f212621a7ce38ba6a246095984482f4de20f9f  $work/rustup-init" | shasum -a 256 -c -
  chmod +x "$work/rustup-init"
  "$work/rustup-init" -y --no-modify-path --profile minimal --default-toolchain 1.99.0 --target aarch64-apple-darwin
fi
cargo install --locked --version "=$TAURI_CLI" tauri-cli >/dev/null 2>&1 || cargo install --locked --version "=$TAURI_CLI" tauri-cli
sw_vers; xcodebuild -version; cargo --version; cargo tauri --version
out=$work/out; rm -rf "$out"; mkdir -p "$out"
cd "$repo/examples/tauri-apple-probe/src-tauri"
for t in aarch64-apple-darwin; do
  APPLE_SIGNING_IDENTITY=- cargo tauri build --ci --target "$t" --bundles app
  app=$CARGO_TARGET_DIR/$t/release/bundle/macos/TauriAppleProbe.app
  python3 -I "$repo/scripts/tauri-apple/compare.py" manifest "$app" -o "$out/$t.json"
  { codesign -dvvv --entitlements - "$app" 2>&1; codesign --verify --strict --deep --verbose=2 "$app" 2>&1; echo "verify rc=$?"; } > "$out/$t.codesign.txt" || true
  echo "== $t"; cat "$out/$t.codesign.txt"
done
python3 - "$out" "$TAURI_CLI" <<'PY'
import json, os, subprocess, sys
out, cli = sys.argv[1], sys.argv[2]
sh = lambda *a: subprocess.run(a, capture_output=True, text=True).stdout.strip()
res = {"source": "scripts/tauri-apple/mac_oracle.sh (10.INIX-745)", "macos": sh("sw_vers", "-productVersion"), "xcode": sh("xcodebuild", "-version").replace("\n", " "),
       "tauri_cli": cli, "rustc": sh("rustc", "--version"), "apps": {}}
for t in ("aarch64-apple-darwin",):
    res["apps"][t] = {"manifest": json.load(open(os.path.join(out, t + ".json"))), "codesign": open(os.path.join(out, t + ".codesign.txt")).read()}
print("===== TAURI-APPLE-ORACLE BEGIN =====")
print(json.dumps(res, indent=1, sort_keys=True))
print("===== TAURI-APPLE-ORACLE END =====")
PY
