#!/bin/bash
# 14.787: Live iOS and tvOS XCUITest acceptance lane on Linux k3s-runners under dxrun.
#   --only ios   builds UIProbe.app + LaunchUITests.xctest for arm64-apple-ios17.0-simulator
#                and runs xcuitest_run.py --target ios --springboard --require-test testLaunchByBundleId.
#   --only tvos  builds TVLab.app from examples/tvos-lab (or unpacks TVLab-appletvsimulator.ipa if present),
#                builds tvOS stand-ins (lshost, notifyhost, simbridge, simfb, iosurf, xcconfig) and
#                LaunchUITests.xctest for arm64-apple-tvos17.0-simulator, and runs xcuitest_run.py
#                --target tvos --simroot "$TVOS_SIMROOT" --require-test testLaunchByBundleId.
#
# Usage: bash scripts/darwinuser/xcuitest787_linux.sh [--only ios|tvos] OUT_DIR [EVIDENCE_DIR]
set -euo pipefail

ONLY=ios
while [ $# -gt 0 ]; do
  case "$1" in
    --only)
      [ $# -ge 2 ] || { echo "usage: xcuitest787_linux.sh [--only ios|tvos] OUT_DIR [EVIDENCE_DIR]" >&2; exit 2; }
      ONLY=$2
      shift 2
      ;;
    --only=*)
      ONLY=${1#--only=}
      shift
      ;;
    -h|--help)
      echo "usage: xcuitest787_linux.sh [--only ios|tvos] OUT_DIR [EVIDENCE_DIR]"
      exit 0
      ;;
    --)
      shift
      break
      ;;
    -*)
      echo "xcuitest787: unknown option: $1" >&2
      exit 2
      ;;
    *)
      break
      ;;
  esac
done

case "$ONLY" in
  ios|tvos) ;;
  *) echo "xcuitest787: invalid --only value: $ONLY (want ios or tvos)" >&2; exit 2 ;;
esac

OUT=${1:?usage: xcuitest787_linux.sh [--only ios|tvos] OUT_DIR [EVIDENCE_DIR]}
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)
EVIDENCE=${2:-${INIX_SIM_EVIDENCE_DIR:-$OUT/evidence}}
mkdir -p "$EVIDENCE"
EVIDENCE=$(cd "$EVIDENCE" && pwd)

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
SB_UDID=5B865000-0000-4000-8000-000000000865
TIMEOUT=${XCUITEST787_TIMEOUT:-900}
LANE_T0=$(date +%s)

for v in INIX_CLANG INIX_SWIFT_BIN INIX_SDK_IPHONESIMULATOR INIX_RCODESIGN DXROOT DXRUN INIX_MACHBROKER; do
  [ -n "${!v:-}" ] || { echo "xcuitest787: $v is not set (source the consumer env.sh)" >&2; exit 2; }
done

work=$(mktemp -d "$OUT/xcuitest787-${ONLY}.XXXXXX")
evict_pid=
SL=

save_evidence() {
  local dest="$EVIDENCE/xcuitest787-$ONLY"
  mkdir -p "$dest" 2>/dev/null || return 0
  for f in "$work/build.log" "$work/xcuitest.log" "$work/verdict.txt"; do
    [ -f "$f" ] && cp "$f" "$dest/" 2>/dev/null || true
  done
  if [ -n "$SL" ] && [ -d "$SL" ]; then
    find "$SL" -path '*/Logs/*.log' -size -50M -exec cp {} "$dest/" \; 2>/dev/null || true
  fi
  if [ -d "$work/run" ]; then
    find "$work/run" -maxdepth 3 -name '*.log' -size -50M -exec cp {} "$dest/" \; 2>/dev/null || true
  fi
  return 0
}

cleanup() {
  if [ -n "$evict_pid" ]; then
    kill "$evict_pid" 2>/dev/null || true
    wait "$evict_pid" 2>/dev/null || true
  fi
  save_evidence
  rm -rf "$work"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

fail() {
  echo "xcuitest787 ($ONLY): FAIL $*" >&2
  if [ -f "$work/build.log" ]; then
    tail -n 40 "$work/build.log" >&2 || true
  fi
  if [ -f "$work/xcuitest.log" ]; then
    tail -n 60 "$work/xcuitest.log" >&2 || true
  fi
  [ ! -s "$work/verdict.txt" ] || cat "$work/verdict.txt" >&2
  exit 1
}

# mo-jd0wzg: name the first fault in the device log. It reports only, the result of the lane is that of xcuitest_run.py.
verdict() {
  local log
  log=$(find "$SL" -name 'launch-*.log' 2>/dev/null | head -n 1 || true)
  [ -z "$log" ] || python3 -I "$HERE/xcuitest787_verdict.py" "$log" "$work/xcuitest.log" | tee "$work/verdict.txt" || true
}

# Build a Swift resource directory matching scripts/xctest/run.py so swiftc finds
# Apple SDK headers without conflicting with Linux overlay headers.
make_swift_res() {
  local sw_usr res e
  sw_usr=$(cd "$INIX_SWIFT_BIN/.." && pwd)
  res="$work/swift-res/lib/swift"
  mkdir -p "$res"
  for e in "$sw_usr"/lib/swift/*; do
    [ -e "$e" ] || continue
    case "$(basename "$e")" in
      CoreFoundation|Block|dispatch|os|_FoundationCShims|_foundation_unicode) continue ;;
    esac
    ln -s "$e" "$res/$(basename "$e")"
  done
  sed 's/header "/header "shims\//g' "$sw_usr/lib/swift/shims/module.modulemap" > "$res/module.modulemap"
  printf '%s\n' "$res"
}

LD_BIN=${INIX_LD64_LLD:-$(dirname "$INIX_CLANG")/ld64.lld}
[ -x "$LD_BIN" ] || fail "ld64.lld not found at $LD_BIN"
SWIFT_RES=$(make_swift_res)
SW_CLANG_INC=$(cd "$INIX_SWIFT_BIN/.." && pwd)/lib/swift/clang/include

compile_shim() {
  local triple=$1 sdk=$2 out=$3
  "$INIX_CLANG" -target "$triple" -isysroot "$sdk" -c \
    "$REPO/examples/api-canaries/src/compiler_rt_shim.c" -o "$out"
}

build_launch_xctest() {
  local triple=$1 sdk=$2 dev=$3 akey=$4 dep=$5 out_dir=$6
  local obj="$work/LaunchUITests.o" bin="$work/LaunchUITests.bin"
  local shim="$work/shim.o" limits="$work/limits.o"
  # mo-jd0wzg: XCTest gives up after 60 s, and a slow device needs longer. A third of the run's time leaves enough for the boot and the test.
  "$INIX_CLANG" -target "$triple" -isysroot "$sdk" -O1 "-DXCUITEST787_LIMIT=$((TIMEOUT / 3))" -c "$HERE/xcuitest787_limits.m" -o "$limits" || return 1
  if [ -d "$dev/usr/lib/XCTest.swiftmodule" ]; then
    compile_shim "$triple" "$sdk" "$shim" || return 1
    "$INIX_SWIFT_BIN/swiftc" \
      -target "$triple" -sdk "$sdk" -resource-dir "$SWIFT_RES" \
      -Xcc -isystem -Xcc "$SW_CLANG_INC" \
      -module-cache-path "$work/mc-test" -Xcc "-fmodules-cache-path=$work/cmc-test" \
      -swift-version 6 -parse-as-library \
      -F "$dev/Library/Frameworks" -I "$dev/usr/lib" \
      -module-name LaunchUITests -wmo -c \
      "$REPO/examples/xctest-probe/Tests/LaunchUITests.swift" -o "$obj" || return 1
    "$INIX_CLANG" \
      -target "$triple" -isysroot "$sdk" "--ld-path=$LD_BIN" -mlinker-version=1000 -bundle \
      "$obj" "$limits" "$shim" \
      "-L$sdk/usr/lib/swift" "-F$dev/Library/Frameworks" "-L$dev/usr/lib" \
      -framework Foundation -lobjc -framework XCTest -framework XCUIAutomation \
      -Wl,-rpath,@loader_path/Frameworks -Wl,-rpath,@executable_path/Frameworks \
      -o "$bin" || return 1
  else
    # DXROOT's AppleTVSimulator.platform/Developer/usr/lib omits .swiftmodule; build the
    # identical LaunchUITests/testLaunchByBundleId test case in Objective-C against XCTest.framework.
    cat > "$work/LaunchUITests.m" <<'OBJC'
#import <XCTest/XCTest.h>

@interface LaunchUITests : XCTestCase
@end

@implementation LaunchUITests
- (void)testLaunchByBundleId {
    NSString *bid = NSProcessInfo.processInfo.environment[@"INIX_TARGET_APP_ID"]
        ?: @"uk.co.dynacom.inix.uiprobe";
    XCUIApplication *app = [[XCUIApplication alloc] initWithBundleIdentifier:bid];
    [app launch];
    XCTAssertEqual(app.state, XCUIApplicationStateRunningForeground);
    [app terminate];
}
@end
OBJC
    "$INIX_CLANG" \
      -target "$triple" -isysroot "$sdk" "--ld-path=$LD_BIN" -mlinker-version=1000 -fobjc-arc -bundle \
      "-F$dev/Library/Frameworks" "-L$dev/usr/lib" \
      -framework Foundation -framework XCTest -framework XCUIAutomation \
      -Wl,-rpath,@loader_path/Frameworks -Wl,-rpath,@executable_path/Frameworks \
      -o "$bin" "$work/LaunchUITests.m" "$limits" || return 1
  fi
  python3 -I - "$akey" "$dep" "$sdk/SDKSettings.json" "$bin" "$out_dir" "$REPO/scripts/bundle" <<'PY' || return 1
import os, sys
sys.path.insert(0, sys.argv[6])
from assemble import assemble
spec = {
    "kind": "xctest",
    "platform": sys.argv[1],
    "name": "LaunchUITests",
    "bundle_id": "uk.co.dynacom.inix.uiprobe.LaunchUITests",
    "min_os": sys.argv[2],
    "sdk_settings": sys.argv[3],
    "executable": sys.argv[4],
    "info": {"XCTContainsUITests": True},
}
assemble(spec, sys.argv[5])
PY
  "$INIX_RCODESIGN" sign "$out_dir/LaunchUITests.xctest" || return 1
}

build_tvlab_app() {
  local triple=$1 sdk=$2 dep=$3 out_dir=$4
  local build_dir="$work/tvlab-build"
  local macro_server="" cand
  local -a macro_args=()
  mkdir -p "$build_dir" "$out_dir" || return 1
  for cand in \
    "${INIX_SWIFT_SDKS_PATH:-}/darwin.artifactbundle/OpenAppleMacrosServer" \
    "${INIX_HOME:-}/swift-sdks/darwin.artifactbundle/OpenAppleMacrosServer" \
    "${HOME:-/root}/.swiftpm/swift-sdks/darwin.artifactbundle/OpenAppleMacrosServer"; do
    if [ -n "$cand" ] && [ -x "$cand" ]; then
      macro_server="$cand"
      break
    fi
  done
  if [ -z "$macro_server" ]; then
    echo "xcuitest787 (tvos): OpenAppleMacrosServer not found (checked INIX_SWIFT_SDKS_PATH, INIX_HOME/swift-sdks, HOME/.swiftpm/swift-sdks)" >&2
    return 1
  fi
  macro_args=(-load-plugin-executable "$macro_server#SwiftUIMacros")
  "$INIX_SWIFT_BIN/swiftc" \
    -target "$triple" -sdk "$sdk" -resource-dir "$SWIFT_RES" \
    -Xcc -isystem -Xcc "$SW_CLANG_INC" \
    -module-cache-path "$work/mc-tvlab" -Xcc "-fmodules-cache-path=$work/cmc-tvlab" \
    -swift-version 6 -parse-as-library \
    "${macro_args[@]}" \
    -module-name ShareCore -emit-module -emit-module-path "$build_dir/ShareCore.swiftmodule" \
    -wmo -c "$REPO"/examples/shared-core/Sources/ShareCore/*.swift \
    -o "$build_dir/sharecore.o" || return 1
  "$INIX_SWIFT_BIN/swiftc" \
    -target "$triple" -sdk "$sdk" -resource-dir "$SWIFT_RES" \
    -Xcc -isystem -Xcc "$SW_CLANG_INC" \
    -module-cache-path "$work/mc-tvlab" -Xcc "-fmodules-cache-path=$work/cmc-tvlab" \
    -swift-version 6 -parse-as-library \
    "${macro_args[@]}" \
    -module-name TVLab -I "$build_dir" \
    -wmo -c "$REPO"/examples/tvos-lab/Sources/TVLab/*.swift \
    -o "$build_dir/tvlab.o" || return 1
  compile_shim "$triple" "$sdk" "$build_dir/shim.o" || return 1
  "$INIX_CLANG" \
    -target "$triple" -isysroot "$sdk" "--ld-path=$LD_BIN" -mlinker-version=1000 \
    "$build_dir/tvlab.o" "$build_dir/sharecore.o" "$build_dir/shim.o" \
    "-L$sdk/usr/lib/swift" \
    -framework Foundation -framework SwiftUI -framework UIKit \
    -framework AVFoundation -framework AVKit -framework GameController -framework TVUIKit \
    -Wl,-rpath,@executable_path/Frameworks \
    -o "$build_dir/TVLab" || return 1
  python3 -I - "$dep" "$sdk/SDKSettings.json" "$build_dir/TVLab" "$out_dir" "$REPO/scripts/bundle" "$REPO/examples/tvos-lab/Resources" <<'PY' || return 1
import os, sys
sys.path.insert(0, sys.argv[5])
from assemble import assemble
res = sys.argv[6]
spec = {
    "kind": "app",
    "platform": "appletvsimulator",
    "name": "TVLab",
    "bundle_id": "uk.co.dynacom.inix.tvoslab",
    "min_os": sys.argv[1],
    "sdk_settings": sys.argv[2],
    "executable": sys.argv[3],
    "partial_plists": [os.path.join(res, "Info.plist")],
    "privacy": os.path.join(res, "PrivacyInfo.xcprivacy"),
}
assemble(spec, sys.argv[4])
PY
  "$INIX_RCODESIGN" sign "$out_dir/TVLab.app" || return 1
}

if [ "$ONLY" = "ios" ]; then
  . "$HERE/sb865_seed.sh"
  for v in SIMROOT INIX_SIM_DEVELOPER INIX_SIM_FRAMEBUFFER INIX_SIMBRIDGE INIX_LSHOST; do
    [ -n "${!v:-}" ] || fail "$v is not set"
  done

  SDK="$INIX_SDK_IPHONESIMULATOR"
  TRIPLE="arm64-apple-ios17.0-simulator"
  SIM_DEV="$INIX_SIM_DEVELOPER"
  XCCONFIG=${INIX_XCCONFIG:-"$work/xcconfig"}

  (
    echo "=== xcuitest787 (ios): build UIProbe.app + LaunchUITests.xctest ==="
    if [ -z "${INIX_XCCONFIG:-}" ]; then
      "$INIX_CLANG" --target=arm64-apple-ios18.0-simulator -isysroot "$SDK" -fuse-ld=lld -O1 \
        -framework Foundation -lobjc -o "$XCCONFIG" "$HERE/fixtures/xcconfig.m" || exit 1
    fi
    shim="$work/shim-host.o"
    compile_shim "$TRIPLE" "$SDK" "$shim" || exit 1
    "$INIX_SWIFT_BIN/swiftc" \
      -target "$TRIPLE" -sdk "$SDK" -resource-dir "$SWIFT_RES" \
      -Xcc -isystem -Xcc "$SW_CLANG_INC" \
      -module-cache-path "$work/mc-host" -Xcc "-fmodules-cache-path=$work/cmc-host" \
      -swift-version 6 -parse-as-library \
      -module-name Probe -wmo -c \
      "$REPO/examples/ui-probes/Sources/UIProbesCore/Layout.swift" \
      "$REPO/examples/ui-probes/Sources/UIProbesCore/Plurals.swift" \
      "$REPO/examples/xctest-probe/Host/SceneApp.swift" \
      "$REPO/examples/ui-probes/probes/uikit/UIKitProbes.swift" \
      -o "$work/host.o" || exit 1
    "$INIX_CLANG" \
      -target "$TRIPLE" -isysroot "$SDK" "--ld-path=$LD_BIN" -mlinker-version=1000 \
      "$work/host.o" "$shim" "-L$SDK/usr/lib/swift" \
      -framework Foundation -framework UIKit \
      -o "$work/UIProbe" || exit 1
    python3 -I - "$SDK/SDKSettings.json" "$work/UIProbe" "$work/bundles" "$REPO/scripts/bundle" <<'PY' || exit 1
import sys
sys.path.insert(0, sys.argv[4])
from assemble import assemble
spec = {
    "kind": "app",
    "platform": "iphonesimulator",
    "name": "UIProbe",
    "bundle_id": "uk.co.dynacom.inix.uiprobe",
    "min_os": "17.0",
    "sdk_settings": sys.argv[1],
    "executable": sys.argv[2],
    "info": {
        "UIApplicationSceneManifest": {
            "UIApplicationSupportsMultipleScenes": False,
            "UISceneConfigurations": {
                "UIWindowSceneSessionRoleApplication": [
                    {
                        "UISceneConfigurationName": "Default Configuration",
                        "UISceneDelegateClassName": "SceneDelegate",
                    }
                ]
            },
        }
    },
}
assemble(spec, sys.argv[3])
PY
    "$INIX_RCODESIGN" sign "$work/bundles/UIProbe.app" || exit 1
    build_launch_xctest "$TRIPLE" "$SDK" "$SIM_DEV" "iphonesimulator" "17.0" "$work/bundles" || exit 1
    # Without this library SpringBoard aborts in some boots, see xcuitest787_springboard.m.
    "$INIX_CLANG" -target "$TRIPLE" -isysroot "$SDK" "--ld-path=$LD_BIN" -mlinker-version=1000 -O1 -fobjc-arc -dynamiclib \
      -framework Foundation -install_name @rpath/springboard.dylib -o "$work/springboard.dylib" "$HERE/xcuitest787_springboard.m" || exit 1
    "$INIX_RCODESIGN" sign "$work/springboard.dylib" || exit 1
  ) > "$work/build.log" 2>&1 || fail "iOS build failed"

  # Resolve SIM_LAUNCH_HOME so INIX_SB_LSD_SEED matches its fixed BUILDINFO path when available.
  SL="$work/sl"
  inix_home=${INIX_HOME:-}
  while [ "${inix_home%/}" != "$inix_home" ]; do inix_home=${inix_home%/}; done
  if [ -n "${INIX_SB_LSD_SEED:-}" ] && [ -f "$INIX_SB_LSD_SEED/BUILDINFO" ] && [ -r "$INIX_SB_LSD_SEED/BUILDINFO" ] &&
     [ -n "$inix_home" ] && [ "${inix_home#/}" != "$inix_home" ]; then
    seed_sl=$(sed -n '/^sl /{s///p;q;}' "$INIX_SB_LSD_SEED/BUILDINFO" 2>/dev/null || true)
    want_sl="$inix_home/consumer-ci/sb865/sl"
    if [ "$seed_sl" = "$want_sl" ] &&
       [ ! -L "$inix_home" ] && [ ! -L "$inix_home/consumer-ci" ] &&
       [ ! -L "$inix_home/consumer-ci/sb865" ] && [ ! -L "$seed_sl" ]; then
      real_home=$(realpath -m "$inix_home" 2>/dev/null || true)
      real_sl=$(realpath -m "$seed_sl" 2>/dev/null || true)
      if [ -n "$real_home" ] && [ "$real_sl" = "$real_home/consumer-ci/sb865/sl" ] &&
         [ -z "$(sb865_seed_check "$INIX_SB_LSD_SEED" "$seed_sl" "$SB_UDID" 2>/dev/null || echo invalid)" ]; then
        SL=$seed_sl
      fi
    fi
  fi
  export SIM_LAUNCH_HOME="$SL"

  python3 -I "$HERE/sb865_evict.py" "${inix_home:-$SIMROOT}" &
  evict_pid=$!
  timeout "${SB865_EVICT_WAIT:-180}" tail --pid="$evict_pid" -f /dev/null 2>/dev/null \
    || echo "xcuitest787 (ios): page cache evict still running: continuing"

  rm -rf "$SL"
  mkdir -p "$SL" "$work/run"
  sb865_seed "${INIX_SB_LSD_SEED:-}" "$SIM_LAUNCH_HOME" "$SB_UDID"

  echo "xcuitest787 (ios): running xcuitest_run.py --target ios"
  rc=0
  INIX_JOB_ENV_com_apple_SpringBoard="DYLD_INSERT_LIBRARIES=$work/springboard.dylib" \
  python3 -I "$HERE/xcuitest_run.py" \
    --target ios \
    --springboard \
    --udid "$SB_UDID" \
    --host-app "$work/bundles/UIProbe.app" \
    --xctest "$work/bundles/LaunchUITests.xctest" \
    --xcconfig "$XCCONFIG" \
    --require-test testLaunchByBundleId \
    --timeout "$TIMEOUT" \
    --work "$work/run" 2>&1 | tee "$work/xcuitest.log" || rc=$?
  verdict
  [ "$rc" -eq 0 ] || fail "iOS xcuitest_run.py failed (rc $rc)"
  echo "xcuitest787 (ios): PASS in $(( $(date +%s) - LANE_T0 )) s"
  exit 0
fi

# --- tvOS lane (--only tvos) ---
[ -n "${TVOS_SIMROOT:-}" ] || fail "TVOS_SIMROOT is not set (pull via scripts/ci/simrt-inputs.sh pull)"
[ -d "$TVOS_SIMROOT" ] || fail "TVOS_SIMROOT does not exist: $TVOS_SIMROOT"

SDKS_ROOT=${INIX_SDK_IPHONESIMULATOR%/iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk}
TVOS_SDK=${INIX_SDK_APPLETVSIMULATOR:-"$SDKS_ROOT/AppleTVSimulator.platform/Developer/SDKs/AppleTVSimulator.sdk"}
[ -d "$TVOS_SDK" ] || fail "AppleTVSimulator.sdk not found at $TVOS_SDK"

XCODE_APP=$(sed -n 's/^app //p' "$DXROOT/.inix-dxroot" 2>/dev/null || true)
XCODE_APP=${XCODE_APP:-Xcode_27.app}
TVOS_DEV_CANDIDATES=()
[ -n "${INIX_TVOS_SIM_DEVELOPER:-}" ] && TVOS_DEV_CANDIDATES+=("$INIX_TVOS_SIM_DEVELOPER")
[ -n "${TVOS_SIMROOT_HOME:-}" ] && TVOS_DEV_CANDIDATES+=("$TVOS_SIMROOT_HOME/Developer")
case "$TVOS_SIMROOT" in
  */Runtime.simruntime/Contents/Resources/RuntimeRoot)
    TVOS_DEV_CANDIDATES+=("${TVOS_SIMROOT%/Runtime.simruntime/Contents/Resources/RuntimeRoot}/Developer")
    ;;
  */RuntimeRoot)
    TVOS_DEV_CANDIDATES+=("${TVOS_SIMROOT%/RuntimeRoot}/Developer")
    ;;
esac
TVOS_DEV_CANDIDATES+=(
  "$SDKS_ROOT/AppleTVSimulator.platform/Developer"
  "$DXROOT/Applications/$XCODE_APP/Contents/Developer/Platforms/AppleTVSimulator.platform/Developer"
  "$DXROOT/Applications/Xcode_27.app/Contents/Developer/Platforms/AppleTVSimulator.platform/Developer"
)
TVOS_DEV=
for cand in "${TVOS_DEV_CANDIDATES[@]}"; do
  if [ -d "$cand/Library/Frameworks/XCTest.framework" ] && [ -d "$cand/Library/Xcode/Agents/XCTRunner.app" ]; then
    TVOS_DEV="$cand"
    break
  fi
done
if [ -z "$TVOS_DEV" ]; then
  echo "xcuitest787 (tvos): checked AppleTVSimulator Developer candidates:" >&2
  for cand in "${TVOS_DEV_CANDIDATES[@]}"; do
    echo "  - $cand" >&2
    if [ -d "$cand" ]; then
      ls -la "$cand" >&2 || true
    fi
  done
  fail "AppleTVSimulator platform Developer dir with XCTest.framework and XCTRunner.app not found"
fi

TVOS_STANDIN_TARGET=${INIX_TVOS_SIM_TARGET:-arm64-apple-tvos18.0-simulator}
TVOS_TEST_TARGET="arm64-apple-tvos17.0-simulator"
TVOS_BIN="$work/tvos-bin"
mkdir -p "$TVOS_BIN/SimFramebuffer.framework" "$work/tvlab" "$work/bundles" "$work/run"

(
  echo "=== xcuitest787 (tvos): build tvOS stand-ins + LaunchUITests.xctest ==="
  # AppleTVSimulator.sdk marks mach_msg and posix_spawn unavailable on tvOS,
  # though the tvOS simulator's libSystem exports them (matching simctl.py).
  "$INIX_CLANG" --target="$TVOS_STANDIN_TARGET" -isysroot "$TVOS_SDK" -fuse-ld=lld -O1 \
    -D__TVOS_PROHIBITED= -D__TVOS_UNAVAILABLE= \
    -o "$TVOS_BIN/lshost-tvos" "$HERE/fixtures/lshost.c" || exit 1
  "$INIX_CLANG" --target="$TVOS_STANDIN_TARGET" -isysroot "$TVOS_SDK" -fuse-ld=lld -O1 \
    -D__TVOS_PROHIBITED= -D__TVOS_UNAVAILABLE= \
    -o "$TVOS_BIN/notifyhost-tvos" "$HERE/fixtures/notifyhost.c" || exit 1
  INIX_SIM_TARGET="$TVOS_STANDIN_TARGET" INIX_SIM_SDK="$TVOS_SDK" \
    bash "$HERE/simbridge/build.sh" "$TVOS_BIN/simbridge-tvos" || exit 1
  INIX_SIM_TARGET="$TVOS_STANDIN_TARGET" INIX_SIM_SDK="$TVOS_SDK" \
    sh "$HERE/simfb/build.sh" "$TVOS_BIN/SimFramebuffer.framework/SimFramebuffer" || exit 1
  INIX_SIM_TARGET="$TVOS_STANDIN_TARGET" INIX_SIM_SDK="$TVOS_SDK" \
    sh "$HERE/iosurf/build.sh" "$TVOS_BIN/libinix_iosurface_tvos.dylib" || exit 1
  "$INIX_CLANG" --target="$TVOS_STANDIN_TARGET" -isysroot "$TVOS_SDK" -fuse-ld=lld -O1 \
    -fobjc-arc -framework Foundation -lobjc \
    -o "$TVOS_BIN/xcconfig-tvos" "$HERE/fixtures/xcconfig.m" || exit 1

  TVLAB_IPA="$REPO/examples/install-artefacts/TVLab-appletvsimulator.ipa"
  if [ -f "$TVLAB_IPA" ]; then
    unzip -q "$TVLAB_IPA" -d "$work/tvlab" || exit 1
  else
    echo "=== xcuitest787 (tvos): build TVLab.app from examples/tvos-lab ==="
    build_tvlab_app "arm64-apple-tvos27.0-simulator" "$TVOS_SDK" "27.0" "$work/tvlab/Payload" || exit 1
  fi
  build_launch_xctest "$TVOS_TEST_TARGET" "$TVOS_SDK" "$TVOS_DEV" "appletvsimulator" "17.0" "$work/bundles" || exit 1
) > "$work/build.log" 2>&1 || fail "tvOS build failed"

for f in \
  "$TVOS_BIN/lshost-tvos" \
  "$TVOS_BIN/notifyhost-tvos" \
  "$TVOS_BIN/simbridge-tvos" \
  "$TVOS_BIN/SimFramebuffer.framework/SimFramebuffer" \
  "$TVOS_BIN/libinix_iosurface_tvos.dylib" \
  "$TVOS_BIN/xcconfig-tvos"; do
  test -f "$f" || fail "missing tvOS stand-in output: $f"
done
test -d "$work/bundles/LaunchUITests.xctest" || fail "missing tvOS LaunchUITests.xctest"

TVLAB_APP=$(ls -d "$work"/tvlab/Payload/*.app | head -n 1 || true)
[ -d "$TVLAB_APP" ] || fail "TVLab.app not found after preparing tvOS host app"

SL="$work/sl"
mkdir -p "$SL"
export SIM_LAUNCH_HOME="$SL"
export INIX_LSHOST="$TVOS_BIN/lshost-tvos"
export INIX_NOTIFYHOST="$TVOS_BIN/notifyhost-tvos"
export INIX_SIMBRIDGE="$TVOS_BIN/simbridge-tvos"
export INIX_SIM_FRAMEBUFFER="$TVOS_BIN/SimFramebuffer.framework/SimFramebuffer"
export INIX_IOSURFACE="$TVOS_BIN/libinix_iosurface_tvos.dylib"
if [ -z "${INIX_SIM_RUN:-}" ] && ! command -v sim-run >/dev/null 2>&1; then
  mkdir -p "$work/bin"
  printf '#!/bin/sh\nexec sh "%s/simrun.sh" "$@"\n' "$HERE" > "$work/bin/sim-run"
  chmod +x "$work/bin/sim-run"
  export INIX_SIM_RUN="$work/bin/sim-run"
fi
export INIX_SIM_LAUNCH=${INIX_SIM_LAUNCH:-$(command -v sim-launch || echo "$HERE/simlaunch.py")}
unset INIX_SIM_SOFTMTL INIX_SOFTMTL INIX_SOFTMTL_GPU || true

echo "xcuitest787 (tvos): running xcuitest_run.py --target tvos"
rc=0
python3 -I "$HERE/xcuitest_run.py" \
  --target tvos \
  --simroot "$TVOS_SIMROOT" \
  --platform-dev "$TVOS_DEV" \
  --xcconfig "$TVOS_BIN/xcconfig-tvos" \
  --host-app "$TVLAB_APP" \
  --xctest "$work/bundles/LaunchUITests.xctest" \
  --require-test testLaunchByBundleId \
  --timeout "$TIMEOUT" \
  --work "$work/run" 2>&1 | tee "$work/xcuitest.log" || rc=$?
verdict
if [ "$rc" -ne 0 ]; then
  echo "xcuitest787 (tvos): diagnostic listing of PineBoard and frontboard plists under $TVOS_SIMROOT" >&2
  find "$TVOS_SIMROOT" -maxdepth 5 -iname "*pineboard*" >&2 2>/dev/null || true
  grep -rli "frontboard.systemappservices" \
    "$TVOS_SIMROOT/System/Library/LaunchDaemons" \
    "$TVOS_SIMROOT/System/Library/LaunchAngels" \
    "$TVOS_SIMROOT/System/Library/LaunchAgents" \
    "$TVOS_SIMROOT/Library/LaunchDaemons" \
    "$TVOS_SIMROOT/Library/LaunchAgents" \
    "$TVOS_SIMROOT/Developer/Library/LaunchDaemons" \
    "$TVOS_SIMROOT/Developer/Library/LaunchAgents" >&2 2>/dev/null || true
  fail "tvOS xcuitest_run.py failed (rc $rc)"
fi
echo "xcuitest787 (tvos): PASS in $(( $(date +%s) - LANE_T0 )) s"
