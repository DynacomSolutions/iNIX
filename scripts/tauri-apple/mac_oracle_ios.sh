#!/bin/bash
# 10.INIX-781: the Mac side of the Tauri iOS lane. Builds examples/tauri-ios-probe with the stock tauri-cli 3.0.0-alpha.4 (crates.io, unpatched),
# XcodeGen 2.46.0 (the Linux pin, built from its source) and Xcode: `tauri ios init --ci`, then `tauri ios build --ci --target aarch64`.
# No signing identity is on the Mac runner, so an `xcodebuild` in front of Xcode's adds CODE_SIGNING_ALLOWED=NO to the build and archive calls
# and skips the export (the export is 9.INIX-681's, already compared with Xcode's). Prints, between markers, the .xcarchive's Info.plist and file
# list and scripts/tauri-apple/compare.py's manifest of the archived app (artifacts do not register on the Mac runners).
# Dispatch: gh workflow run xctest-oracle.yml -f ref=<branch> -f runner=xcode27 -f script=scripts/tauri-apple/mac_oracle_ios.sh
# The JSON between the markers is examples/tauri-ios-probe/mac-oracle.json.
set -euo pipefail
repo=$(cd "$(dirname "$0")/../.." && pwd)
TAURI_CLI=${TAURI_CLI:-3.0.0-alpha.4}; XCODEGEN=2.46.0
work=${RUNNER_TEMP:-${TMPDIR:-/tmp}}/tauri-ios-oracle; mkdir -p "$work"
# rustup and cargo at their default places under a job-local HOME: tauri-cli passes CARGO_* and RUST_* to Xcode's "Build Rust Code" phase but not
# RUSTUP_HOME, and Xcode sets the phase's HOME build setting to the account's home (/Users/<user>), so the shim below passes HOME=$HOME to Xcode;
# otherwise the rustup proxy reads the runner's ~/.rustup and swift-rs finds no llvm-objcopy in that sysroot (runs 43506936114, 43512301732)
export HOME=$work/home; mkdir -p "$HOME"
export RUSTUP_HOME=$HOME/.rustup CARGO_HOME=$HOME/.cargo PATH=$HOME/.cargo/bin:$PATH
if ! command -v cargo >/dev/null || ! cargo --version | grep -q '^cargo 1\.99\.0'; then
  curl -fsSL -o "$work/rustup-init" https://static.rust-lang.org/rustup/archive/1.29.3/aarch64-apple-darwin/rustup-init
  echo "63752a1919a3a4793173ec70f8f212621a7ce38ba6a246095984482f4de20f9f  $work/rustup-init" | shasum -a 256 -c -
  chmod +x "$work/rustup-init"
  "$work/rustup-init" -y --no-modify-path --profile minimal --default-toolchain 1.99.0 --target aarch64-apple-ios
fi
rustup target add aarch64-apple-ios >/dev/null
# swift-rs 1.0.8 on Xcode 27: SwiftPM makes the plugins' @_cdecl exports local and swift-rs makes them global again with rustup's llvm-objcopy;
# without llvm-tools it only warns and the app does not link (undefined _init_plugin_opener, _register_plugin, ...: run 43503247556)
rustup component add llvm-tools >/dev/null
cargo install --locked --version "=$TAURI_CLI" tauri-cli >/dev/null 2>&1 || cargo install --locked --version "=$TAURI_CLI" tauri-cli
if [ ! -x "$work/xcodegen/bin/xcodegen" ]; then
  curl -fsSL -o "$work/xcodegen.tar.gz" "https://github.com/yonaskolb/XcodeGen/archive/refs/tags/$XCODEGEN.tar.gz"
  rm -rf "$work/xcodegen-src"; mkdir -p "$work/xcodegen-src" "$work/xcodegen/bin"; tar -xzf "$work/xcodegen.tar.gz" -C "$work/xcodegen-src" --strip-components 1
  (cd "$work/xcodegen-src" && swift build -c release --product xcodegen >/dev/null && cp "$(swift build -c release --show-bin-path)/xcodegen" "$work/xcodegen/bin/" &&
   cp -R "$(swift build -c release --show-bin-path)"/XcodeGen_XcodeGenKit.bundle "$work/xcodegen/bin/" 2>/dev/null || true)
fi
# xcodebuild: Xcode's, unsigned (no identity on the runner); the export is skipped
mkdir -p "$work/shim"; cat > "$work/shim/xcodebuild" <<'SH'
#!/bin/bash
for a in "$@"; do [ "$a" = -exportArchive ] && { echo "mac_oracle_ios: export skipped (no identity on the Mac runner)"; exit 0; }; done
for a in "$@"; do case "$a" in build|archive) exec /usr/bin/xcodebuild "$@" CODE_SIGNING_ALLOWED=NO HOME="$HOME" ;; esac; done
exec /usr/bin/xcodebuild "$@"
SH
chmod +x "$work/shim/xcodebuild"
export PATH=$work/shim:$work/xcodegen/bin:$PATH
sw_vers; xcodebuild -version; cargo --version; cargo tauri --version; xcodegen --version
src=$work/probe; rm -rf "$src"; cp -R "$repo/examples/tauri-ios-probe" "$src"
cd "$src/src-tauri"
cargo tauri ios init --ci
cargo tauri ios build --ci --target aarch64 || true   # the export is skipped, so tauri finds no .ipa and fails after the archive
arc=$src/src-tauri/gen/apple/build/tauri-ios-probe_iOS.xcarchive
if [ ! -d "$arc" ]; then
  # diagnostics (10.INIX-781: undefined plugin symbols on Xcode 27): the Swift static libraries, their cdecl symbols, swift-rs's build output
  echo "mac_oracle_ios: no archive at $arc"; t=$src/src-tauri/target/aarch64-apple-ios/release
  find "$t/build" -name 'lib*.a' -path '*swift-rs*' | while read -r a; do echo "== $a"; nm -m "$a" 2>/dev/null | grep -E '_(init_plugin_opener|log_stdout|register_plugin|run_plugin_command|on_webview_created)$' || echo "   (none of the symbols)"; done
  set +e +o pipefail
  for d in "$t"/build/tauri-*/ "$t"/build/tauri-plugin-opener-*/; do [ -f "$d/output" ] || continue; echo "== $d"; grep -E 'cargo:(rustc-link|warning)|Command|Products|llvm-objcopy' "$d/output" "$d/stderr" 2>/dev/null | cut -c1-400; done
  for e in "own" "stripped"; do
    if [ $e = own ]; then r=$(rustc --print sysroot 2>&1); else r=$(env -i HOME="$HOME" PATH="$PATH" TERM="${TERM:-dumb}" rustc --print sysroot 2>&1); fi
    echo "== rustc sysroot ($e environment): $r"; ls "$r/lib/rustlib/aarch64-apple-darwin/bin/" 2>&1
  done
  echo "== which -a rustc:"; which -a rustc; rustup show 2>&1 | head -20
  echo "== llvm-tools files:"; grep -i objcopy "$(rustc --print sysroot)/lib/rustlib/manifest-llvm-tools-preview-aarch64-apple-darwin" 2>&1 | head; find "$(rustc --print sysroot)" -name '*objcopy*' 2>&1 | head
  exit 1
fi
app=$(ls -d "$arc"/Products/Applications/*.app)
python3 -I "$repo/scripts/tauri-apple/compare.py" manifest "$app" -o "$work/app.json"
python3 - "$arc" "$work/app.json" "$TAURI_CLI" "$src/src-tauri/gen/apple" <<'PY'
import base64, glob, json, os, plistlib, subprocess, sys
arc, appj, cli, gen = sys.argv[1:5]
app = glob.glob(os.path.join(arc, "Products", "Applications", "*.app"))[0]
sh = lambda *a: subprocess.run(a, capture_output=True, text=True).stdout.strip()
files = sorted(os.path.relpath(os.path.join(r, n), arc) for r, ds, ns in os.walk(arc) for n in ds + ns)
res = {"source": "scripts/tauri-apple/mac_oracle_ios.sh (10.INIX-781)", "macos": sh("sw_vers", "-productVersion"), "xcode": sh("/usr/bin/xcodebuild", "-version").replace("\n", " "),
       "tauri_cli": cli, "rustc": sh("rustc", "--version"), "archive_info": plistlib.load(open(os.path.join(arc, "Info.plist"), "rb")),
       "archive_files": files, "app": json.load(open(appj)),
       # the app's resources that Xcode's tools (actool, ibtool, Info.plist processing) write, byte for byte, and actool's catalog as assetutil reads it
       "resources": {n: base64.b64encode(open(os.path.join(app, n), "rb").read()).decode() for n in sorted(os.listdir(app)) + ["LaunchScreen.storyboardc/Info.plist"]
                     if n.endswith((".png", ".plist")) and os.path.isfile(os.path.join(app, n))},
       "assets_car_info": json.loads(sh("xcrun", "assetutil", "--info", os.path.join(app, "Assets.car")) or "null"),
       "pbxproj_versions": sorted(set(l.strip() for l in open(os.path.join(gen, "tauri-ios-probe.xcodeproj", "project.pbxproj")) if "CURRENT_PROJECT_VERSION" in l or "MARKETING_VERSION" in l))}
print("===== TAURI-IOS-ORACLE BEGIN =====")
print(json.dumps(res, indent=1, sort_keys=True, default=str))
print("===== TAURI-IOS-ORACLE END =====")
PY
