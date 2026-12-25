#!/bin/bash
# mo-4zvmmv: the watchOS and visionOS acceptance lane: examples/sim-probe, built on Linux, runs and passes its UI tests in Apple's simulator runtime under dxrun.
#   watchvision_linux.sh PLATFORM OUT_DIR [EVIDENCE_DIR]      PLATFORM is watchos or visionos
# 1. Build SimProbe.app and SimProbeUITests.xctest for the platform's simulator. visionOS: also test uiready.m, which makes a UI test wait for the window of its app.
# 2. Run: simdevice.sh installs the app, opens it through the shell and keeps the screen. The app must stay alive, and its own colour must be on the screen.
# 3. Test: simdevice.sh runs both UI tests (launch by bundle identifier; read a label and press a button). Both must pass. visionOS: the test must have waited for the window.
# Needs INIX_SIM_RUNTIME (the folder that scripts/ci/simrt-inputs.sh pull prints) and the env.sh of the setup action (components swift and dxrun).
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$HERE/../.." && pwd)
usage="usage: watchvision_linux.sh watchos|visionos OUT_DIR [EVIDENCE_DIR]"
case "${1:-}" in
watchos) PLAT=WatchSimulator AKEY=watchsimulator MIN=10.0 TRIPLE=arm64-apple-watchos10.0-simulator ;;
visionos) PLAT=XRSimulator AKEY=xrsimulator MIN=1.0 TRIPLE=arm64-apple-xros1.0-simulator ;;
*) echo "$usage" >&2; exit 2 ;;
esac
platform=$1; [ -n "${2:-}" ] || { echo "$usage" >&2; exit 2; }
for v in INIX_CLANG INIX_SWIFT_BIN INIX_SDK_IPHONESIMULATOR INIX_RCODESIGN DXROOT DXRUN INIX_MACHBROKER INIX_SIM_RUNTIME; do
  [ -n "${!v:-}" ] || { echo "watchvision: $v is not set" >&2; exit 2; }
done
mkdir -p "$2"; OUT=$(cd "$2" && pwd); EVIDENCE=${3:-$OUT/evidence}; mkdir -p "$EVIDENCE"; EVIDENCE=$(cd "$EVIDENCE" && pwd)
work=$(mktemp -d "$OUT/watchvision-$platform.XXXXXX")
export SIM_LAUNCH_HOME=$work/sl INIX_SIM_GPU_LOGS=$EVIDENCE; mkdir "$SIM_LAUNCH_HOME"
watch=
stop_watch() { [ -z "$watch" ] || { kill "$watch" 2>/dev/null || true; wait "$watch" 2>/dev/null || true; watch=; }; }
finish() {
  stop_watch
  find "$SIM_LAUNCH_HOME" -path '*/Logs/*.log' -size -50M -exec cp {} "$EVIDENCE/" \; 2>/dev/null || true
  rm -rf "$work"
}
trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
fail() { echo "watchvision ($platform): FAIL $1" >&2; [ -z "${2:-}" ] || tail -n 60 "$2" >&2; exit 1; }
t0=$(date +%s)

# --- 1. build
SDK=${INIX_SDK_IPHONESIMULATOR%/iPhoneSimulator.platform/*}/$PLAT.platform/Developer/SDKs/$PLAT.sdk
DEV=$INIX_SIM_RUNTIME/Developer
[ -d "$SDK" ] || fail "no $PLAT.sdk beside INIX_SDK_IPHONESIMULATOR"
[ -d "$DEV/usr/lib/XCTest.swiftmodule" ] || fail "$DEV has no XCTest.swiftmodule"
build() {
  local sw res e ld=${INIX_LD64_LLD:-$(dirname "$INIX_CLANG")/ld64.lld}
  sw=$(cd "$INIX_SWIFT_BIN/.." && pwd); res=$work/swift-res/lib/swift; mkdir -p "$res"
  for e in "$sw"/lib/swift/*; do   # the Apple SDK's headers win over the Linux overlays (as scripts/xctest/run.py)
    case "$(basename "$e")" in CoreFoundation | Block | dispatch | os | _FoundationCShims | _foundation_unicode) ;; *) ln -s "$e" "$res/" ;; esac
  done
  sed 's/header "/header "shims\//g' "$sw/lib/swift/shims/module.modulemap" > "$res/module.modulemap"
  swc() {
    "$INIX_SWIFT_BIN/swiftc" -target "$TRIPLE" -sdk "$SDK" -resource-dir "$res" -Xcc -isystem -Xcc "$sw/lib/swift/clang/include" \
      -module-cache-path "$work/mc" -Xcc "-fmodules-cache-path=$work/cmc" -swift-version 6 -parse-as-library -wmo "$@"
  }
  ldc() { "$INIX_CLANG" -target "$TRIPLE" -isysroot "$SDK" "--ld-path=$ld" -mlinker-version=1000 "-L$SDK/usr/lib/swift" "$@"; }
  "$INIX_CLANG" -target "$TRIPLE" -isysroot "$SDK" -c "$REPO/examples/api-canaries/src/compiler_rt_shim.c" -o "$work/shim.o" || return 1
  swc -module-name SimProbe -c "$REPO/examples/sim-probe/SimProbe.swift" -o "$work/app.o" || return 1
  ldc "$work/app.o" "$work/shim.o" -framework Foundation -framework SwiftUI -o "$work/SimProbe" || return 1
  swc -F "$DEV/Library/Frameworks" -I "$DEV/usr/lib" -module-name SimProbeUITests -c "$REPO/examples/sim-probe/Tests/SimProbeUITests.swift" -o "$work/tests.o" || return 1
  ldc -bundle "$work/tests.o" "$work/shim.o" "-F$DEV/Library/Frameworks" "-L$DEV/usr/lib" -framework Foundation -framework XCTest -framework XCUIAutomation \
    -Wl,-rpath,@loader_path/Frameworks -Wl,-rpath,@executable_path/Frameworks -o "$work/SimProbeUITests" || return 1
  python3 -I - "$REPO/scripts/bundle" "$AKEY" "$MIN" "$SDK/SDKSettings.json" "$work" <<'P' || return 1
import sys
sys.path.insert(0, sys.argv[1])
from assemble import assemble
platform, min_os, settings, work = sys.argv[2:6]
base = {"platform": platform, "min_os": min_os, "sdk_settings": settings}
info = {"WKApplication": True, "WKWatchOnly": True} if platform == "watchsimulator" else {"UIApplicationSceneManifest": {"UIApplicationSupportsMultipleScenes": True, "UISceneConfigurations": {}}}
assemble(dict(base, kind="app", name="SimProbe", bundle_id="uk.co.dynacom.inix.simprobe", executable=work + "/SimProbe", info=info), work + "/b")
assemble(dict(base, kind="xctest", name="SimProbeUITests", bundle_id="uk.co.dynacom.inix.simprobe.uitests", executable=work + "/SimProbeUITests", info={"XCTContainsUITests": True}), work + "/b")
P
  "$INIX_RCODESIGN" sign "$work/b/SimProbe.app" && "$INIX_RCODESIGN" sign "$work/b/SimProbeUITests.xctest"
}
build > "$EVIDENCE/build.log" 2>&1 || fail "the probe did not build" "$EVIDENCE/build.log"
echo "watchvision ($platform): built SimProbe.app and SimProbeUITests.xctest in $(($(date +%s) - t0)) s"
uiready_selftest() {
  local root; root=$(sh "$REPO/scripts/ci/simroot-layout.sh" "$INIX_SIM_RUNTIME") || return 1
  INIX_SIM_TARGET=$TRIPLE INIX_SIM_SDK=$SDK bash "$HERE/uiready/build.sh" --selftest "$work/uiready" || return 1
  SIMROOT=$root SIMHOME=$work/uiready-home sh "$HERE/simrun.sh" 120 "$work/uiready"
}
if [ "$platform" = visionos ]; then
  uiready_selftest > "$EVIDENCE/uiready.log" 2>&1 || fail "uiready did not pass its test" "$EVIDENCE/uiready.log"
  tail -n 1 "$EVIDENCE/uiready.log"
fi

# --- 2. run. The shell shows the app some time after it answers the open request, and that time follows the load of the host. So the device runs until the app is
# on its screen, for at most WATCHVISION_ALIVE seconds (default 900). The app must live until then, and the screenshot of sim-launch must show it too.
python3 -I "$HERE/watchvision_frame.py" --until-seen "$work/seen" "$SIM_LAUNCH_HOME" "$platform" "$work/screen.png" > /dev/null 2>&1 & watch=$!
bash "$HERE/simdevice.sh" run "$platform" --alive "${WATCHVISION_ALIVE:-900}" --done-file "$work/seen" --screenshot "$EVIDENCE/$platform.png" "$work/b/SimProbe.app" > "$EVIDENCE/run.log" 2>&1 \
  || fail "the app did not run" "$EVIDENCE/run.log"
stop_watch
grep -E '^(uk\.co\.dynacom\.inix\.simprobe: [0-9]+|alive after|screenshot )' "$EVIDENCE/run.log"
python3 -I "$HERE/watchvision_frame.py" "$platform" "$EVIDENCE/$platform.png" || fail "the app is not on the screen"
echo "watchvision ($platform): run PASS at $(($(date +%s) - t0)) s"

# --- 3. test
bash "$HERE/simdevice.sh" test "$platform" --host-app "$work/b/SimProbe.app" --xctest "$work/b/SimProbeUITests.xctest" --work "$work/t" \
  --require-test testLaunchByBundleId --require-test testButtonCounts > "$EVIDENCE/test.log" 2>&1 || fail "the UI tests failed" "$EVIDENCE/test.log"
grep -E "^Test Case .*(passed|failed)|Executed [0-9]+ test" "$EVIDENCE/test.log"
if [ "$platform" = visionos ]; then
  grep -oE "uiready: the window of process [0-9]+ is in front after [0-9.]+ s" "$EVIDENCE/test.log" || fail "the UI tests did not wait for the window of the app" "$EVIDENCE/test.log"
fi
echo "watchvision ($platform): test PASS, all in $(($(date +%s) - t0)) s"
