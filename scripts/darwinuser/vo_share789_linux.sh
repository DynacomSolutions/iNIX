#!/bin/bash
# 14.789: Live Linux k3s-runners acceptance lane for VoiceOver XCUITests under dxrun.
# Reuses INIX_SB_LSD_SEED and sb865_evict.py (same pattern as sim_accept466_linux.sh),
# builds UIProbe.app (examples/xctest-probe/Host) and UITests.xctest (the test below)
# for arm64-apple-ios-simulator with the consumer toolchain, and runs:
#   python3 -I scripts/darwinuser/xcuitest_run.py --target ios --springboard --udid "$SB_UDID" \
#     --host-app ... --xctest ... --check-voiceover --require-test testVoiceOverNavigationAndAudit --work ...
# mo-jd0wzg: nothing in this lane is tried a second time. The test waits for a state, then does each step once.
# Usage: bash scripts/darwinuser/vo_share789_linux.sh OUT_DIR [EVIDENCE_DIR]
set -euo pipefail

OUT=${1:?usage: vo_share789_linux.sh OUT_DIR [EVIDENCE_DIR]}
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)
EVIDENCE=${2:-${INIX_SIM_EVIDENCE_DIR:-$OUT/evidence}}
mkdir -p "$EVIDENCE"
EVIDENCE=$(cd "$EVIDENCE" && pwd)

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
SB_UDID=5B865000-0000-4000-8000-000000000865
TARGET=${INIX_SIM_TARGET:-arm64-apple-ios17.0-simulator}
MIN_OS=${VO789_MIN_OS:-17.0}
TIMEOUT=${VO789_TIMEOUT:-1350}
# The time XCTest gives the test, and the time limit it hands to the accessibility audit. 600 s is Xcode's default. The lane had 180 s, and on a
# busy runner the audit test alone took 175 s.
TEST_TIMEOUT=${VO789_TEST_TIMEOUT:-600}
LANE_T0=$(date +%s)

. "$HERE/sb865_seed.sh"

for v in INIX_SWIFT_BIN INIX_CLANG INIX_SDK_IPHONESIMULATOR INIX_RCODESIGN SIMROOT INIX_SIM_DEVELOPER INIX_SIM_FRAMEBUFFER INIX_SIMBRIDGE; do
  [ -n "${!v:-}" ] || { echo "vo789: $v is not set (source the consumer env.sh)" >&2; exit 2; }
done
SIM_LAUNCH=${INIX_SIM_LAUNCH:-$(command -v sim-launch || true)}
[ -n "$SIM_LAUNCH" ] || { echo "vo789: sim-launch not found (set INIX_SIM_LAUNCH)" >&2; exit 2; }
SIM_RUN=${INIX_SIM_RUN:-$(command -v sim-run || true)}
[ -n "$SIM_RUN" ] || { echo "vo789: sim-run not found (set INIX_SIM_RUN)" >&2; exit 2; }
export INIX_SIM_LAUNCH="$SIM_LAUNCH"
export INIX_SIM_RUN="$SIM_RUN"

work=$(mktemp -d "$OUT/vo789.XXXXXX")
SL="$work/sl"
evict_pid=

save_evidence() {
  mkdir -p "$EVIDENCE" 2>/dev/null || return 0
  for f in "$work/build.log" "$work/xcuitest.out" "$work/verdict.txt" "$work/xcuitest-run/UITests.xctestconfiguration"; do
    [ -f "$f" ] && cp "$f" "$EVIDENCE/" 2>/dev/null || true
  done
  if [ -n "${SL:-}" ] && [ -d "$SL" ]; then
    find "$SL" -path '*/Logs/*.log' -size -50M -exec cp {} "$EVIDENCE/" \; 2>/dev/null || true
    find "$SL" -name 'launch-*.log' -size -50M -exec cp {} "$EVIDENCE/" \; 2>/dev/null || true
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

# Resolve SIM_LAUNCH_HOME so INIX_SB_LSD_SEED matches its fixed BUILDINFO path when available.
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

# Evict setup page cache before launching SpringBoard so memory stays clean.
python3 -I "$HERE/sb865_evict.py" "${inix_home:-$SIMROOT}" &
evict_pid=$!
timeout "${SB865_EVICT_WAIT:-180}" tail --pid="$evict_pid" -f /dev/null 2>/dev/null \
  || echo "vo789: page cache evict still running: continuing"

# 1. Build UIProbe.app, UITests.xctest, and xcconfig if absent.
mkdir -p "$work/build" "$work/bundles" "$work/mc" "$work/cmc"

# mo-jd0wzg: the lane has its own test. examples/xctest-probe/Tests/UITests.swift (2.INIX-506) measures on a Mac how many attempts
# VoiceOver needs, so it tries again and hides errors. Here an attempt that fails is a fault, and it must fail the lane.
cat > "$work/build/UITests.swift" <<'SWIFT'
import XCTest

/// In xcuitest787_limits.m: how long XCTest waits for a snapshot of the app and for a touch.
@_silgen_name("xcuitest787_set_request_limits") func setRequestLimits()

// The app starts once, and each step runs once, when the state it needs is there:
//   - VoiceOver can read the app only when the app answers. A new app first loads its accessibility code, on its main thread, and launch()
//     does not wait for that. VoiceOver asks when the app comes to the front, for a few seconds, and then not again until the screen changes.
//     On a slow node it asked too early and stayed silent. So the test first waits until the app answers a query for its element. Then it
//     touches the element once: VoiceOver reads what is under a finger.
//   - A move needs a VoiceOver that has read the app. Before that it fails ("No speech available") or moves over the home screen.
//     enable() does not wait for this: the lane turns VoiceOver on before the test, and then enable() returns at once.
//     currentSpeech() returns the last phrase and moves nothing, so the test can ask for it until the phrase is one of the app.
//     One start of the app means that the phrase cannot be left over from an earlier one.
//   - The audit needs the app's accessibility server ("Invalid XCUIApplication" without it). VoiceOver reads the app through that
//     server, so the audit comes after the moves.
final class UITests: XCTestCase {
    /// What VoiceOver says for the only element of the app, on a Mac too (docs/research/artifacts/inix-506-final.txt).
    static let element = "Back button"
    /// How long the app may need to answer, and VoiceOver to read it, in seconds: half of the time that the test has (--test-timeout).
    static let limit: TimeInterval = 300

    @MainActor
    func testVoiceOverNavigationAndAudit() throws {
        guard #available(iOS 27.0, *) else { return XCTFail("XCUIVoiceOverService needs the iOS 27.0 runtime") }
        continueAfterFailure = false
        let app = XCUIApplication(bundleIdentifier: "uk.co.dynacom.inix.uiprobe")
        app.launch()
        setRequestLimits()
        let back = app.buttons["Back"]
        guard back.waitForExistence(timeout: Self.limit) else { return XCTFail("The app did not show its element within \(Self.limit) s") }
        print("INIX506 the app is ready")
        let voiceOver = XCUIDevice.shared.voiceOverService
        try voiceOver.enable()
        print("INIX506 enable ok")
        back.tap()
        let start = Date()
        var phrase = "nothing"
        while !phrase.contains(Self.element) {
            guard Date().timeIntervalSince(start) < Self.limit else {
                return XCTFail("VoiceOver did not read the touched element within \(Self.limit) s. Its last phrase: \(phrase)")
            }
            Thread.sleep(forTimeInterval: 0.5)
            if let output = try? voiceOver.currentSpeech() { phrase = output.utterance }
        }
        print("INIX506 VoiceOver read the element \(Int(Date().timeIntervalSince(start))) s after the touch: \(phrase)")

        let steps: [(name: String, run: @MainActor () throws -> XCUIVoiceOverService.Output)] = [
            ("moveForward", voiceOver.moveForward), ("currentSpeech", voiceOver.currentSpeech), ("moveBackward", voiceOver.moveBackward),
            ("moveIn", voiceOver.moveIn), ("moveOut", voiceOver.moveOut),
        ]
        for step in steps {
            let start = Date()
            let output = try step.run()
            // XCTest gives each of these steps 9 s.
            print("INIX506 \(step.name): \(output) in \(String(format: "%.1f", Date().timeIntervalSince(start))) s")
            XCTAssertTrue(output.utterance.contains(Self.element), "\(step.name) left the app: \(output.utterance)")
        }

        try app.performAccessibilityAudit()
        print("INIX506 audit default ok")
        try voiceOver.disable()
    }
}
SWIFT

RESOURCES=
if [ -n "${INIX_SWIFT_SDKS_PATH:-}" ] && [ -d "$INIX_SWIFT_SDKS_PATH/darwin.artifactbundle/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/swift" ]; then
  RESOURCES="$INIX_SWIFT_SDKS_PATH/darwin.artifactbundle/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/swift"
else
  SW_LIB="$(cd "$(dirname "$INIX_SWIFT_BIN")/lib/swift" && pwd)"
  RESOURCES="$work/swift-res/lib/swift"
  mkdir -p "$RESOURCES"
  for e in "$SW_LIB"/*; do
    base=$(basename "$e")
    case "$base" in
      CoreFoundation|Block|dispatch|os|_FoundationCShims|_foundation_unicode) continue ;;
    esac
    ln -s "$e" "$RESOURCES/$base"
  done
  sed 's/header "/header "shims\//g' "$SW_LIB/shims/module.modulemap" > "$RESOURCES/module.modulemap"
fi

XCCONFIG=${INIX_XCCONFIG:-}
# The first step that fails ends the build. Bash ignores set -e inside "{ ...; } || ...", and the lane then booted a device without a test.
set +e
(
  set -e
  # Availability shim: returns 1 for #available(iOS 27.0, *) on the iOS 27.0 simulator runtime.
  "$INIX_CLANG" --target="$TARGET" -isysroot "$INIX_SDK_IPHONESIMULATOR" -DINIX_AVAIL_YES \
    -c "$REPO/examples/api-canaries/src/compiler_rt_shim.c" -o "$work/build/shim.o"

  # Host app: UIProbe.app (UIScene UIKit host from examples/xctest-probe/Host/SceneApp.swift + examples/ui-probes).
  "$INIX_SWIFT_BIN/swiftc" -target "$TARGET" -sdk "$INIX_SDK_IPHONESIMULATOR" -resource-dir "$RESOURCES" \
    -module-cache-path "$work/mc" -Xcc "-fmodules-cache-path=$work/cmc" \
    -swift-version 6 -parse-as-library -module-name Probe -wmo -c \
    "$REPO/examples/ui-probes/Sources/UIProbesCore/"*.swift \
    "$REPO/examples/xctest-probe/Host/SceneApp.swift" \
    "$REPO/examples/ui-probes/probes/uikit/UIKitProbes.swift" \
    -o "$work/build/host.o"

  "$INIX_CLANG" --target="$TARGET" -isysroot "$INIX_SDK_IPHONESIMULATOR" -fuse-ld=lld -mlinker-version=1000 \
    "$work/build/host.o" "$work/build/shim.o" \
    "-L$INIX_SDK_IPHONESIMULATOR/usr/lib/swift" \
    -framework Foundation -framework UIKit \
    -o "$work/build/UIProbe"

  # UI test bundle: UITests.xctest.
  "$INIX_SWIFT_BIN/swiftc" -target "$TARGET" -sdk "$INIX_SDK_IPHONESIMULATOR" -resource-dir "$RESOURCES" \
    -module-cache-path "$work/mc" -Xcc "-fmodules-cache-path=$work/cmc" \
    -swift-version 6 -parse-as-library \
    -F "$INIX_SIM_DEVELOPER/Library/Frameworks" -I "$INIX_SIM_DEVELOPER/usr/lib" \
    -module-name UITests -wmo -c \
    "$work/build/UITests.swift" \
    -o "$work/build/UITests.o"
  # XCTest gives up after 60 s, and a slow device needs longer: half of the time that the test has, like the limit in the test.
  "$INIX_CLANG" --target="$TARGET" -isysroot "$INIX_SDK_IPHONESIMULATOR" -O1 "-DXCUITEST787_LIMIT=$((TEST_TIMEOUT / 2))" \
    -c "$HERE/xcuitest787_limits.m" -o "$work/build/limits.o"

  "$INIX_CLANG" --target="$TARGET" -isysroot "$INIX_SDK_IPHONESIMULATOR" -fuse-ld=lld -mlinker-version=1000 -bundle \
    "$work/build/UITests.o" "$work/build/limits.o" "$work/build/shim.o" \
    "-L$INIX_SDK_IPHONESIMULATOR/usr/lib/swift" \
    "-F$INIX_SIM_DEVELOPER/Library/Frameworks" "-L$INIX_SIM_DEVELOPER/usr/lib" \
    -framework Foundation -lobjc -framework XCTest -framework XCUIAutomation \
    -Wl,-rpath,@loader_path/Frameworks -Wl,-rpath,@executable_path/Frameworks \
    -o "$work/build/UITests.bin"

  python3 -I - "$INIX_SDK_IPHONESIMULATOR/SDKSettings.json" "$work/build" "$MIN_OS" <<'PY'
import json, os, sys
sdk_settings, build_dir, min_os = sys.argv[1:4]
host_spec = {
    "kind": "app",
    "platform": "iphonesimulator",
    "name": "UIProbe",
    "bundle_id": "uk.co.dynacom.inix.uiprobe",
    "min_os": min_os,
    "sdk_settings": sdk_settings,
    "executable": os.path.join(build_dir, "UIProbe"),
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
xctest_spec = {
    "kind": "xctest",
    "platform": "iphonesimulator",
    "name": "UITests",
    "bundle_id": "uk.co.dynacom.inix.uiprobe.UITests",
    "min_os": min_os,
    "sdk_settings": sdk_settings,
    "executable": os.path.join(build_dir, "UITests.bin"),
    "info": {"XCTContainsUITests": True},
}
with open(os.path.join(build_dir, "host.json"), "w", encoding="utf-8") as fh:
    json.dump(host_spec, fh)
with open(os.path.join(build_dir, "xctest.json"), "w", encoding="utf-8") as fh:
    json.dump(xctest_spec, fh)
PY

  python3 -I "$REPO/scripts/bundle/assemble.py" "$work/build/host.json" "$work/bundles"
  python3 -I "$REPO/scripts/bundle/assemble.py" "$work/build/xctest.json" "$work/bundles"
  "$INIX_RCODESIGN" sign "$work/bundles/UIProbe.app"
  "$INIX_RCODESIGN" sign "$work/bundles/UITests.xctest"

  if [ -z "$XCCONFIG" ] || [ ! -x "$XCCONFIG" ]; then
    XCCONFIG="$work/build/xcconfig"
    "$INIX_CLANG" --target=arm64-apple-ios18.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" -fuse-ld=lld -O1 \
      -framework Foundation -lobjc -o "$XCCONFIG" "$HERE/fixtures/xcconfig.m"
  fi

  # Lightweight os_log stderr tap for VoiceOver (vot) and axassetsd failure diagnostics.
  "$INIX_CLANG" --target="$TARGET" -isysroot "$INIX_SDK_IPHONESIMULATOR" -O1 -g0 -dynamiclib -fuse-ld=lld -mlinker-version=1000 \
    -install_name @rpath/oslog_tap.dylib -o "$work/build/oslog_tap.dylib" "$HERE/softmtl/oslog.c"
  "$INIX_RCODESIGN" sign "$work/build/oslog_tap.dylib"

  # Without this library SpringBoard aborts in some boots, see xcuitest787_springboard.m.
  "$INIX_CLANG" --target="$TARGET" -isysroot "$INIX_SDK_IPHONESIMULATOR" -O1 -fobjc-arc -dynamiclib -fuse-ld=lld -mlinker-version=1000 \
    -framework Foundation -install_name @rpath/springboard.dylib -o "$work/build/springboard.dylib" "$HERE/xcuitest787_springboard.m"
  "$INIX_RCODESIGN" sign "$work/build/springboard.dylib"
) >"$work/build.log" 2>&1
rc=$?
set -e
[ "$rc" -eq 0 ] || { tail -n 60 "$work/build.log" >&2; echo "vo789: FAIL build UIProbe.app / UITests.xctest" >&2; exit 1; }
if [ -z "$XCCONFIG" ] || [ ! -x "$XCCONFIG" ]; then
  XCCONFIG="$work/build/xcconfig"
fi

# 2. Seed LaunchServices DB and run VoiceOver UI tests through xcuitest_run.py --check-voiceover.
echo "vo789: === VoiceOver RuntimeRoot discovery ==="
python3 -I "$HERE/vo_share815.py" --inspect-simroot "$SIMROOT" || true
python3 -I - "$SIMROOT" <<'PY' || true
import json
import os
import plistlib
import sys

simroot = sys.argv[1]
plist_path = os.path.join(
    simroot,
    "System",
    "Library",
    "LaunchDaemons",
    "com.apple.accessibility.axAuditDaemon.deviceservice.plist",
)
if os.path.isfile(plist_path):
    with open(plist_path, "rb") as fh:
        doc = plistlib.load(fh)
    info = {
        "path": plist_path,
        "Label": doc.get("Label"),
        "Program": doc.get("Program"),
        "ProgramArguments": doc.get("ProgramArguments"),
        "MachServices": doc.get("MachServices"),
        "EnableTransactions": doc.get("EnableTransactions"),
        "POSIXSpawnType": doc.get("POSIXSpawnType"),
        "Disabled": doc.get("Disabled"),
    }
    print("vo789: axAuditDaemon.deviceservice plist:")
    print(json.dumps(info, indent=2, sort_keys=True, default=str))
else:
    print("vo789: axAuditDaemon.deviceservice plist not found at %s" % plist_path)

ld_dir = os.path.join(simroot, "System", "Library", "LaunchDaemons")
keywords = ("audio", "media", "speech", "tts", "voice")
if os.path.isdir(ld_dir):
    matched = []
    for entry in sorted(os.listdir(ld_dir)):
        if not entry.endswith(".plist"):
            continue
        low = entry.lower()
        if not any(kw in low for kw in keywords):
            continue
        p = os.path.join(ld_dir, entry)
        try:
            with open(p, "rb") as fh:
                doc = plistlib.load(fh)
            mach = sorted((doc.get("MachServices") or {}).keys())
            matched.append({
                "plist": entry,
                "Label": doc.get("Label"),
                "Disabled": doc.get("Disabled"),
                "MachServices": mach,
            })
        except Exception as exc:
            matched.append({"plist": entry, "error": str(exc)})
    print("vo789: audio/media/speech/tts/voice LaunchDaemons (%d):" % len(matched))
    print(json.dumps(matched, indent=2, sort_keys=True, default=str))

ausp_roots = (
    os.path.join(simroot, "System", "Library", "ExtensionKit", "Extensions"),
    os.path.join(simroot, "System", "Library", "PlugIns"),
)
ausp_exts = []
for root_dir in ausp_roots:
    if not os.path.isdir(root_dir):
        continue
    for dirpath, dirnames, _filenames in os.walk(root_dir):
        dirnames.sort()
        keep = []
        for d in dirnames:
            full_dir = os.path.join(dirpath, d)
            if d.endswith(".appex"):
                if "ausp" in d.lower():
                    plist_file = os.path.join(full_dir, "Info.plist")
                    rel = os.path.relpath(plist_file, simroot)
                    if os.path.isfile(plist_file):
                        try:
                            with open(plist_file, "rb") as fh:
                                doc = plistlib.load(fh)
                            ns_ext = doc.get("NSExtension")
                            ns_point = ns_ext.get("NSExtensionPointIdentifier") if isinstance(ns_ext, dict) else None
                            ausp_exts.append({
                                "plist": rel,
                                "CFBundleIdentifier": doc.get("CFBundleIdentifier"),
                                "EXAppExtensionAttributes": doc.get("EXAppExtensionAttributes"),
                                "NSExtensionPointIdentifier": ns_point,
                                "NSExtension": ns_ext,
                            })
                        except Exception as exc:
                            ausp_exts.append({"plist": rel, "error": str(exc)})
            else:
                keep.append(d)
        dirnames[:] = keep
print("vo789: *AUSP*.appex Info.plist (%d):" % len(ausp_exts))
print(json.dumps(ausp_exts, indent=2, sort_keys=True, default=str))
PY
echo "vo789: === Live VoiceOver XCUITest (UIProbe.app + UITests.xctest) ==="
rm -rf "$SL" "$work/xcuitest-run"
mkdir -p "$SL" "$work/xcuitest-run"
sb865_seed "${INIX_SB_LSD_SEED:-}" "$SIM_LAUNCH_HOME" "$SB_UDID"

t0=$(date +%s)
rc=0
OSLOG_JOB_ENV="DYLD_INSERT_LIBRARIES=$work/build/oslog_tap.dylib INIX_SOFTMTL_OSLOG=1"
INIX_JOB_ENV_com_apple_SpringBoard="DYLD_INSERT_LIBRARIES=$work/build/springboard.dylib" \
INIX_JOB_ENV_com_apple_VoiceOverTouch="$OSLOG_JOB_ENV INIX_SOFTMTL_OSLOG_BT=fallback" \
python3 -I "$HERE/xcuitest_run.py" \
  --target ios \
  --springboard \
  --udid "$SB_UDID" \
  --host-app "$work/bundles/UIProbe.app" \
  --xctest "$work/bundles/UITests.xctest" \
  --xcconfig "$XCCONFIG" \
  --check-voiceover \
  --require-test testVoiceOverNavigationAndAudit \
  --timeout "$TIMEOUT" \
  --test-timeout "$TEST_TIMEOUT" \
  --work "$work/xcuitest-run" \
  >"$work/xcuitest.out" 2>&1 || rc=$?

echo "vo789: xcuitest_run rc $rc in $(( $(date +%s) - t0 )) s"
cat "$work/xcuitest.out"
device_log=$(find "$SL" -name 'launch-*.log' 2>/dev/null | head -n 1 || true)
[ -z "$device_log" ] || python3 -I "$HERE/xcuitest787_verdict.py" "$device_log" "$work/xcuitest.out" | tee "$work/verdict.txt" || true
if [ "$rc" -ne 0 ]; then
  launch_log=$(find "$SL" -name 'launch-*.log' 2>/dev/null | head -n 1 || true)
  if [ -n "$launch_log" ] && [ -f "$launch_log" ]; then
    echo "vo789: === VoiceOver/AX daemon diagnostics from $(basename "$launch_log") ==="
    python3 -I - "$launch_log" "$SIMROOT" "$HERE" "$SL/$SB_UDID/data" <<'PY' || true
import collections
import os
import plistlib
import re
import sys

path, simroot, here, dev_data = sys.argv[1:5]
lifecycle_re = re.compile(
    r'prewarm|VoiceOver|vot\b|AccessibilityUIServer|axAudit|AXAudit|accessibilityAudit|audit|Audit|axassets|testmanagerd|loaded job|demand launch|exited status|lshost: register "|lshost: check-in "|0x3ef|0x3f2|0x32c|AUSP|IOSurface|crash record'
)
exc_re = re.compile(
    r'Terminating app due to uncaught exception|First throw call stack|(?i:Assertion failure)|libc\+\+abi|uncaught target signal|FATAL|NSException'
)
unknown_re = re.compile(r'lshost: unknown "([^"]+)" \((0x[0-9a-fA-F]+)\)(?: from pid (\d+))?')
vot_start_re = re.compile(r'loaded job com\.apple\.VoiceOverTouch started: pid (\d+)')
daemon_diag_re = re.compile(r'vot\[|TextToSpeech|axassetsd|mobileassetd|\bpkd\b|\bscrod\b|UIProbe|AUSP|0x3ef|0x3f2|0x32c')
uiprobe_pid_re = re.compile(r'(?:UIProbe\[(\d+)\]|(?:UIProbe|uiprobe)[^\n]*?\bpid\s+(\d+)\b)')
crash_re = re.compile(
    r'dxrun: crash record: signal (\d+) esr 0x([0-9a-fA-F]+) far 0x([0-9a-fA-F]+) '
    r'pc 0x([0-9a-fA-F]+) lr 0x([0-9a-fA-F]+) fp 0x([0-9a-fA-F]+) '
    r'insn 0x([0-9a-fA-F]+) exe 0x([0-9a-fA-F]+) dyld 0x([0-9a-fA-F]+) path (.+)$'
)
crash_detail_re = re.compile(r'^\s+(?:x\d+=0x|x\d+ text |#\d+\s+)')
frame_re = re.compile(r'^\s+#(\d+)\s+(?:(?:pc|lr)\s+)?0x([0-9a-fA-F]+)\b')

simbridge_lines = []
lifecycle_lines = []
exc_lines = []
exc_trailing = 0
exc_limit = 120
unknown_counts = collections.Counter()
unknown_sample = {}
unknown_by_pid = collections.defaultdict(list)
vot_pids = []
daemon_diag_lines = []
daemon_diag_total = 0
first_uiprobe_pid = None
axserver_by_pid = collections.Counter()
axserver_sample = {}
crash_blocks = []
active_crash = None
oslog_total = 0
oslog_err_fault = []
oslog_err_uaf_suppressed = 0
oslog_voicedb = []
oslog_voicedb_re = re.compile(
    r'OnDisk|voicedb|voice|Voice|TTS|AUSP|Maui|MacinTalk|Samantha|fallback|Speech|entitle|privilege',
    re.IGNORECASE,
)
oslog_recent = collections.deque(maxlen=80)
oslog_before_first_crash = None

with open(path, "r", errors="replace") as fh:
    for raw in fh:
        line = raw.rstrip("\r\n")
        if line.startswith("oslog ") or "oslog " in line[:32]:
            oslog_total += 1
            oslog_recent.append(line)
            is_uaf_lock = "UAFAutoAssetSet lockAutoAssets" in line or "UAFAssetSet assetNamed" in line
            if "oslog e " in line or "oslog f " in line:
                if is_uaf_lock:
                    oslog_err_uaf_suppressed += 1
                    if oslog_err_uaf_suppressed <= 2 and len(oslog_err_fault) < 120:
                        oslog_err_fault.append(line)
                elif len(oslog_err_fault) < 120:
                    oslog_err_fault.append(line)
            if not is_uaf_lock and len(oslog_voicedb) < 120 and oslog_voicedb_re.search(line):
                oslog_voicedb.append(line)
            continue
        if active_crash is not None:
            if len(active_crash["lines"]) < 60 and crash_detail_re.match(line):
                active_crash["lines"].append(line)
                fm = frame_re.match(line)
                if fm:
                    active_crash["frames"].append((int(fm.group(1)), int(fm.group(2), 16)))
            else:
                active_crash = None

        cm = crash_re.search(line)
        if cm:
            if oslog_before_first_crash is None:
                oslog_before_first_crash = list(oslog_recent)
            active_crash = {
                "record": line[cm.start():],
                "pc": int(cm.group(4), 16),
                "lr": int(cm.group(5), 16),
                "exe": int(cm.group(8), 16),
                "path": cm.group(10).strip(),
                "lines": [],
                "frames": [],
            }
            crash_blocks.append(active_crash)

        if exc_re.search(line):
            if len(exc_lines) < exc_limit:
                exc_lines.append(line)
            exc_trailing = 30
        elif exc_trailing > 0:
            if len(exc_lines) < exc_limit:
                exc_lines.append(line)
            exc_trailing -= 1
        if "simbridge:" in line:
            simbridge_lines.append(line)
        vm = vot_start_re.search(line)
        if vm and vm.group(1) not in vot_pids:
            vot_pids.append(vm.group(1))
        if first_uiprobe_pid is None:
            upm = uiprobe_pid_re.search(line)
            if upm:
                first_uiprobe_pid = upm.group(1) or upm.group(2)
        if (
            "IOSurface not available" not in line
            and "lshost: unknown" not in line
            and daemon_diag_re.search(line)
        ):
            daemon_diag_total += 1
            if len(daemon_diag_lines) < 60:
                daemon_diag_lines.append(line)
        m = unknown_re.search(line)
        if m:
            name, routine, pid = m.group(1), m.group(2), m.group(3) or "unknown"
            key = (name, routine)
            unknown_counts[key] += 1
            unknown_sample.setdefault(key, line)
            unknown_by_pid[pid].append(line)
            if name == "com.apple.iphone.axserver":
                axserver_by_pid[pid] += 1
                axserver_sample.setdefault(pid, line)
            continue
        if "lshost: look-up" not in line and lifecycle_re.search(line):
            lifecycle_lines.append(line)

print("--- uncaught exceptions / aborts / assertions (%d) ---" % len(exc_lines))
for line in exc_lines:
    print(line)

print("--- crash records & symbolicated backtraces (%d) ---" % len(crash_blocks))
if crash_blocks:
    cache_candidates = [
        os.path.join(simroot, "System", "Library", "Caches", "com.apple.dyld", "dyld_sim_shared_cache_arm64"),
        os.path.join(simroot, "Cryptexes", "OS", "System", "Library", "Caches", "com.apple.dyld", "dyld_sim_shared_cache_arm64"),
        os.path.join(simroot, "System", "Cryptexes", "OS", "System", "Library", "Caches", "com.apple.dyld", "dyld_sim_shared_cache_arm64"),
    ]
    cache_path = next((p for p in cache_candidates if os.path.isfile(p) and os.path.isfile(p + ".map")), None)
    sym_cache = None
    sym_err = None
    if cache_path:
        try:
            if here not in sys.path:
                sys.path.insert(0, here)
            import simsym
            sym_cache = simsym.Cache(cache_path)
            print("symbolicator: using %s" % cache_path)
        except Exception as exc:
            sym_err = str(exc)
            print("symbolicator: failed to load %s: %s" % (cache_path, sym_err))
    else:
        print("symbolicator: dyld_sim_shared_cache_arm64 (+ .map) not found under %s" % simroot)

    def sym_addr(addr, exe_base, exe_path):
        if sym_cache is not None:
            try:
                name = sym_cache.name(addr)
            except Exception as exc:
                name = "? (%s)" % exc
        else:
            name = "?"
        if name == "?" and exe_base and exe_base <= addr < exe_base + 0x10000000:
            return "? (%s+0x%x)" % (os.path.basename(exe_path), addr - exe_base)
        return name

    for idx, blk in enumerate(crash_blocks, 1):
        print("[crash %d] %s" % (idx, blk["record"]))
        for detail in blk["lines"]:
            print(detail)
        print("  sym pc 0x%x -> %s" % (blk["pc"], sym_addr(blk["pc"], blk["exe"], blk["path"])))
        print("  sym lr 0x%x -> %s" % (blk["lr"], sym_addr(blk["lr"], blk["exe"], blk["path"])))
        for fidx, faddr in blk["frames"]:
            print("  sym #%d 0x%x -> %s" % (fidx, faddr, sym_addr(faddr, blk["exe"], blk["path"])))
        # Decode and disassemble around pc so stripped Swift/C++ traps are always identifiable.
        if sym_cache is not None:
            try:
                import shutil, struct, subprocess

                def decode_insn_brief(va, w):
                    if (w & 0xFFE0001F) == 0xD4200000:
                        return "brk #0x%x" % ((w >> 5) & 0xFFFF)
                    if (w & 0xFFFF0000) == 0x00000000:
                        return "udf #0x%x" % (w & 0xFFFF)
                    if (w & 0xFFE0001F) == 0xD4400000:
                        return "hlt #0x%x" % ((w >> 5) & 0xFFFF)
                    if (w & 0xFFE0001F) == 0xD4000001:
                        return "svc #0x%x" % ((w >> 5) & 0xFFFF)
                    if w == 0xD65F03C0:
                        return "ret"
                    if w == 0xD65F0BFF:
                        return "retaa"
                    if w == 0xD65F0FFF:
                        return "retab"
                    if (w & 0xFC000000) in (0x14000000, 0x94000000):
                        op = "bl" if (w & 0x80000000) else "b"
                        imm26 = w & 0x03FFFFFF
                        if imm26 & 0x02000000:
                            imm26 -= 0x04000000
                        return "%s 0x%x" % (op, va + (imm26 << 2))
                    return "word 0x%08x" % w

                def read_ascii_preview(target_va, max_len=96):
                    try:
                        raw = sym_cache.read(target_va, max_len)
                    except Exception:
                        return None
                    if not raw:
                        return None
                    nul = raw.find(b"\x00")
                    if nul != -1:
                        raw = raw[:nul]
                    chars = []
                    for b in raw:
                        if 0x20 <= b <= 0x7E:
                            chars.append(chr(b))
                        elif b in (9, 10, 13):
                            chars.append({9: "\\t", 10: "\\n", 13: "\\r"}[b])
                        else:
                            break
                    if len(chars) >= 3:
                        return "".join(chars)
                    return None

                def decode_arm64_window(start_va, code_bytes):
                    branches = []
                    refs = []
                    adrp_regs = {}
                    n = len(code_bytes) // 4
                    for i in range(n):
                        va = start_va + i * 4
                        w = struct.unpack_from("<I", code_bytes, i * 4)[0]
                        if (w & 0xFC000000) in (0x14000000, 0x94000000):
                            op = "bl" if (w & 0x80000000) else "b"
                            imm26 = w & 0x03FFFFFF
                            if imm26 & 0x02000000:
                                imm26 -= 0x04000000
                            branches.append((va, op, va + (imm26 << 2)))
                            if op == "bl":
                                for r in range(19):
                                    adrp_regs.pop(r, None)
                        elif (w & 0x9F000000) == 0x90000000:
                            rd = w & 0x1F
                            imm21 = (((w >> 5) & 0x7FFFF) << 2) | ((w >> 29) & 0x3)
                            if imm21 & 0x100000:
                                imm21 -= 0x200000
                            if rd != 31:
                                adrp_regs[rd] = (va, (va & ~0xFFF) + (imm21 << 12))
                        elif (w & 0x9F000000) == 0x10000000:
                            rd = w & 0x1F
                            imm21 = (((w >> 5) & 0x7FFFF) << 2) | ((w >> 29) & 0x3)
                            if imm21 & 0x100000:
                                imm21 -= 0x200000
                            refs.append((va, "adr", va + imm21))
                            adrp_regs.pop(rd, None)
                        elif (w & 0xFF800000) == 0x91000000:
                            rd = w & 0x1F
                            rn = (w >> 5) & 0x1F
                            imm12 = (w >> 10) & 0xFFF
                            sh = (w >> 22) & 0x1
                            if rn in adrp_regs:
                                _, page = adrp_regs[rn]
                                refs.append((va, "adrp+add", page + (imm12 << (12 if sh else 0))))
                            if rd == rn:
                                adrp_regs.pop(rd, None)
                        elif (w & 0xFFC00000) == 0xF9400000:
                            rd = w & 0x1F
                            rn = (w >> 5) & 0x1F
                            imm12 = (w >> 10) & 0xFFF
                            if rn in adrp_regs:
                                _, page = adrp_regs[rn]
                                refs.append((va, "adrp+ldr", page + (imm12 << 3)))
                            if rd == rn:
                                adrp_regs.pop(rd, None)
                        elif (w & 0xFF000000) in (0x18000000, 0x58000000, 0x98000000):
                            imm19 = (w >> 5) & 0x7FFFF
                            if imm19 & 0x40000:
                                imm19 -= 0x80000
                            refs.append((va, "ldr-lit", va + (imm19 << 2)))
                    return branches, refs

                def read_swift_rel_strings(target_va):
                    try:
                        hdr = sym_cache.read(target_va, 20)
                    except Exception:
                        return []
                    if len(hdr) < 8:
                        return []
                    found = []
                    seen = set()
                    for off in (0, 4, 8, 12, 16):
                        if off + 4 > len(hdr):
                            break
                        rel = struct.unpack_from("<i", hdr, off)[0]
                        if rel == 0 or abs(rel) > 0x10000000:
                            continue
                        cands = [target_va + off + rel]
                        if rel & 1:
                            cands.append(target_va + off + (rel & ~1))
                        for cand_va in cands:
                            name = read_ascii_preview(cand_va, 96)
                            if name and len(name) >= 3 and all(0x20 <= ord(ch) <= 0x7E for ch in name):
                                if (off, name) not in seen:
                                    seen.add((off, name))
                                    found.append((off, name))
                                break
                    return found

                def resolve_sym_ptr(ptr):
                    s = sym_addr(ptr, blk["exe"], blk["path"])
                    if s == "?" and (ptr >> 48):
                        stripped = ptr & 0x0000FFFFFFFFFFFF
                        s2 = sym_addr(stripped, blk["exe"], blk["path"])
                        if s2 != "?":
                            return stripped, s2
                    return ptr, s

                def resolve_stub(target_va):
                    try:
                        stub_bytes = sym_cache.read(target_va, 16)
                    except Exception:
                        return None
                    if len(stub_bytes) < 4:
                        return None
                    w0 = struct.unpack_from("<I", stub_bytes, 0)[0]
                    # Single-instruction direct branch stub: b <dest>
                    if (w0 & 0xFC000000) == 0x14000000:
                        imm26 = w0 & 0x03FFFFFF
                        if imm26 & 0x02000000:
                            imm26 -= 0x04000000
                        dest = target_va + (imm26 << 2)
                        dest_eff, dsym = resolve_sym_ptr(dest)
                        if dsym != "?":
                            return "b -> 0x%x %s" % (dest_eff, dsym)
                    if len(stub_bytes) < 12:
                        return None
                    w1, w2 = struct.unpack_from("<II", stub_bytes, 4)
                    # adrp rd0, #page
                    if (w0 & 0x9F000000) != 0x90000000:
                        return None
                    rd0 = w0 & 0x1F
                    if rd0 == 31:
                        return None
                    imm21 = (((w0 >> 5) & 0x7FFFF) << 2) | ((w0 >> 29) & 0x3)
                    if imm21 & 0x100000:
                        imm21 -= 0x200000
                    page = (target_va & ~0xFFF) + (imm21 << 12)

                    def is_br_reg(insn, reg):
                        # br Xn, braaz Xn, brabz Xn
                        if (insn & 0xFFFFFC1F) in (0xD61F0000, 0xD61F081F, 0xD61F0C1F):
                            return ((insn >> 5) & 0x1F) == reg
                        # braa Xn, Xm / brab Xn, Xm
                        if (insn & 0xFFFFFC00) in (0xD71F0800, 0xD71F0C00):
                            return ((insn >> 5) & 0x1F) == reg
                        return False

                    # Pattern 1: adrp x16/x17, #page; ldr x16/x17, [x16/x17, #off]; br x16/x17
                    if (w1 & 0xFFC00000) == 0xF9400000:
                        rd1 = w1 & 0x1F
                        rn1 = (w1 >> 5) & 0x1F
                        imm12 = (w1 >> 10) & 0xFFF
                        if rn1 == rd0 and is_br_reg(w2, rd1):
                            slot_va = page + (imm12 << 3)
                            try:
                                raw_ptr = sym_cache.read(slot_va, 8)
                            except Exception:
                                return "got 0x%x (unreadable)" % slot_va
                            if len(raw_ptr) == 8:
                                ptr = struct.unpack_from("<Q", raw_ptr, 0)[0]
                                ptr_eff, psym = resolve_sym_ptr(ptr)
                                return "got 0x%x -> 0x%x %s" % (slot_va, ptr_eff, psym)
                    # Pattern 2: adrp rd0, #page; add rd1, rd0, #off; (br rd1 | ldr rd2, [rd1, #off]; br/braa rd2)
                    if (w1 & 0xFF800000) == 0x91000000:
                        rd1 = w1 & 0x1F
                        rn1 = (w1 >> 5) & 0x1F
                        imm12 = (w1 >> 10) & 0xFFF
                        sh = (w1 >> 22) & 0x1
                        if rn1 == rd0:
                            dest = page + (imm12 << (12 if sh else 0))
                            if is_br_reg(w2, rd1):
                                dest_eff, dsym = resolve_sym_ptr(dest)
                                return "add+br -> 0x%x %s" % (dest_eff, dsym)
                            if len(stub_bytes) >= 16 and (w2 & 0xFFC00000) == 0xF9400000:
                                w3 = struct.unpack_from("<I", stub_bytes, 12)[0]
                                rd2 = w2 & 0x1F
                                rn2 = (w2 >> 5) & 0x1F
                                off2 = ((w2 >> 10) & 0xFFF) << 3
                                if rn2 == rd1 and is_br_reg(w3, rd2):
                                    slot_va = dest + off2
                                    try:
                                        raw_ptr = sym_cache.read(slot_va, 8)
                                    except Exception:
                                        return "got 0x%x (unreadable)" % slot_va
                                    if len(raw_ptr) == 8:
                                        ptr = struct.unpack_from("<Q", raw_ptr, 0)[0]
                                        ptr_eff, psym = resolve_sym_ptr(ptr)
                                        return "got 0x%x -> 0x%x %s" % (slot_va, ptr_eff, psym)
                    return None

                def format_branch_target(target):
                    sym = sym_addr(target, blk["exe"], blk["path"])
                    stub_note = resolve_stub(target)
                    if stub_note:
                        return "%s [stub %s]" % (sym, stub_note)
                    return sym

                def describe_ref(kind, target):
                    parts = []
                    t_sym = sym_addr(target, blk["exe"], blk["path"])
                    if t_sym != "?":
                        parts.append(t_sym)
                    preview = read_ascii_preview(target, 96)
                    if preview is not None:
                        parts.append('"%s"' % preview)
                    swift_rels = read_swift_rel_strings(target)
                    if swift_rels:
                        parts.append(
                            "swift-rel " + ", ".join('+%d:"%s"' % (off, nm) for off, nm in swift_rels)
                        )
                    try:
                        raw_ptr = sym_cache.read(target, 8)
                    except Exception:
                        raw_ptr = b""
                    ptr_resolved = False
                    if len(raw_ptr) == 8:
                        ptr = struct.unpack_from("<Q", raw_ptr, 0)[0]
                        if ptr:
                            ptr_eff, p_sym = resolve_sym_ptr(ptr)
                            p_parts = []
                            if p_sym != "?":
                                p_parts.append(p_sym)
                            p_str = read_ascii_preview(ptr_eff, 96)
                            if p_str is not None:
                                p_parts.append('"%s"' % p_str)
                            p_swift = read_swift_rel_strings(ptr_eff)
                            if p_swift:
                                p_parts.append(
                                    "swift-rel " + ", ".join('+%d:"%s"' % (off, nm) for off, nm in p_swift)
                                )
                            if p_parts:
                                ptr_resolved = True
                                parts.append("*0x%x -> %s" % (ptr_eff, " | ".join(p_parts)))
                    exact_sym = t_sym != "?" and "+0x" not in t_sym
                    if kind == "adrp+add" and not exact_sym and preview is None and not swift_rels and not ptr_resolved:
                        try:
                            hex_raw = sym_cache.read(target, 24)
                        except Exception:
                            hex_raw = b""
                        if hex_raw:
                            parts.append("hex=%s" % hex_raw.hex())
                    return " | ".join(parts) if parts else None

                def disasm_llvm_mc(llvm_mc, start_va, code_bytes, branch_map, ref_map, header, pc_va=None, lr_va=None):
                    if not llvm_mc:
                        return
                    n_insns = len(code_bytes) // 4
                    if n_insns <= 0:
                        return
                    mc_in = "\n".join(
                        "0x%02x 0x%02x 0x%02x 0x%02x" % (code_bytes[i * 4], code_bytes[i * 4 + 1], code_bytes[i * 4 + 2], code_bytes[i * 4 + 3])
                        for i in range(n_insns)
                    ) + "\n"
                    dis = subprocess.run(
                        [llvm_mc, "--disassemble", "-triple=aarch64-apple-ios"],
                        input=mc_in, capture_output=True, text=True, timeout=15,
                    )
                    if dis.returncode != 0:
                        print("  llvm-mc failed (rc %d): %s" % (dis.returncode, dis.stderr.strip()))
                        return
                    if dis.stderr.strip():
                        print("  llvm-mc stderr: %s" % dis.stderr.strip())
                    out_lines = [dl.strip() for dl in dis.stdout.splitlines() if dl.strip()]
                    print("  %s" % header)
                    if len(out_lines) == n_insns:
                        for i, dl in enumerate(out_lines):
                            va = start_va + i * 4
                            w = struct.unpack_from("<I", code_bytes, i * 4)[0]
                            mark = " <== pc" if va == pc_va else (" <== lr" if va == lr_va else "")
                            extra = ""
                            if va in branch_map:
                                extra = "  ; %s" % branch_map[va]
                            elif va in ref_map:
                                extra = "  ; %s" % ref_map[va]
                            print("    0x%x: %08x  %s%s%s" % (va, w, dl, extra, mark))
                    else:
                        for dl in out_lines:
                            print("    %s" % dl)

                for label, va in (("pc", blk["pc"]), ("lr", blk["lr"])):
                    try:
                        w = struct.unpack_from("<I", sym_cache.read(va, 4), 0)[0]
                        print("  insn %s 0x%x: 0x%08x (%s)" % (label, va, w, decode_insn_brief(va, w)))
                    except Exception as exc:
                        print("  insn %s 0x%x: unreadable (%s)" % (label, va, exc))

                scan_start = max(0, (blk["pc"] - 1024) & ~3)
                scan_end = (blk["pc"] + 48 + 3) & ~3
                try:
                    scan_code = sym_cache.read(scan_start, scan_end - scan_start)
                except Exception:
                    scan_start = max(0, (blk["pc"] - 384) & ~3)
                    scan_code = sym_cache.read(scan_start, scan_end - scan_start)
                branches, refs = decode_arm64_window(scan_start, scan_code)
                branch_map = {}
                if branches:
                    print("  branches in [0x%x, 0x%x):" % (scan_start, scan_start + len(scan_code)))
                    for va, op, target in branches:
                        sym = format_branch_target(target)
                        branch_map[va] = "%s 0x%x (%s)" % (op, target, sym)
                        mark = " <== pc" if va == blk["pc"] else (" <== lr" if va == blk["lr"] else "")
                        print("    0x%x: %s 0x%x -> %s%s" % (va, op, target, sym, mark))
                ref_map = {}
                if refs:
                    print("  pc-relative refs in [0x%x, 0x%x):" % (scan_start, scan_start + len(scan_code)))
                    for va, kind, target in refs:
                        note = describe_ref(kind, target)
                        if note is not None:
                            ref_map[va] = "%s 0x%x -> %s" % (kind, target, note)
                            print("    0x%x: %s 0x%x -> %s" % (va, kind, target, note))
                        else:
                            print("    0x%x: %s 0x%x" % (va, kind, target))

                llvm_bin = os.environ.get("INIX_LLVM_BIN", "")
                llvm_mc = os.path.join(llvm_bin, "llvm-mc") if llvm_bin else ""
                if not (llvm_mc and os.path.isfile(llvm_mc)):
                    llvm_mc = shutil.which("llvm-mc") or ""
                dis_start = max(scan_start, (blk["pc"] - 768) & ~3)
                dis_code = scan_code[dis_start - scan_start : scan_end - scan_start]
                if llvm_mc:
                    disasm_llvm_mc(
                        llvm_mc, dis_start, dis_code, branch_map, ref_map,
                        "disasm around pc 0x%x (llvm-mc):" % blk["pc"],
                        pc_va=blk["pc"], lr_va=blk["lr"],
                    )
                else:
                    print("  llvm-mc not found in INIX_LLVM_BIN or PATH (Python ARM64 decode shown above)")

                # If lr - 4 is a `bl <callee>`, disassemble the first 16 instructions (64 bytes) of <callee>.
                lr_call_va = blk["lr"] - 4
                if blk["lr"] >= 4 and (blk["lr"] & 3) == 0:
                    try:
                        w_lr = struct.unpack_from("<I", sym_cache.read(lr_call_va, 4), 0)[0]
                    except Exception:
                        w_lr = 0
                    if (w_lr & 0xFC000000) == 0x94000000:
                        imm26 = w_lr & 0x03FFFFFF
                        if imm26 & 0x02000000:
                            imm26 -= 0x04000000
                        callee_va = lr_call_va + (imm26 << 2)
                        callee_sym = format_branch_target(callee_va)
                        print("  callee at lr-4 (0x%x): bl 0x%x -> %s" % (lr_call_va, callee_va, callee_sym))
                        try:
                            callee_code = sym_cache.read(callee_va, 64)
                            c_branches, c_refs = decode_arm64_window(callee_va, callee_code)
                            c_branch_map = {}
                            if c_branches:
                                print("  callee branches in [0x%x, 0x%x):" % (callee_va, callee_va + len(callee_code)))
                                for va, op, target in c_branches:
                                    sym = format_branch_target(target)
                                    c_branch_map[va] = "%s 0x%x (%s)" % (op, target, sym)
                                    print("    0x%x: %s 0x%x -> %s" % (va, op, target, sym))
                            c_ref_map = {}
                            if c_refs:
                                print("  callee pc-relative refs in [0x%x, 0x%x):" % (callee_va, callee_va + len(callee_code)))
                                for va, kind, target in c_refs:
                                    note = describe_ref(kind, target)
                                    if note is not None:
                                        c_ref_map[va] = "%s 0x%x -> %s" % (kind, target, note)
                                        print("    0x%x: %s 0x%x -> %s" % (va, kind, target, note))
                                    else:
                                        print("    0x%x: %s 0x%x" % (va, kind, target))
                            if llvm_mc:
                                disasm_llvm_mc(
                                    llvm_mc, callee_va, callee_code, c_branch_map, c_ref_map,
                                    "disasm callee 0x%x (first %d insns, llvm-mc):" % (callee_va, len(callee_code) // 4),
                                )
                        except Exception as exc:
                            print("  callee 0x%x disasm unavailable: %s" % (callee_va, exc))
            except Exception as exc:
                print("  disasm unavailable: %s" % exc)

print("--- lshost lifecycle / VoiceOver / AX lines (%d) ---" % len(lifecycle_lines))
for line in lifecycle_lines:
    print(line)

axserver_total = sum(c for (name, _), c in unknown_counts.items() if name == "com.apple.iphone.axserver")
other_unknown = [(k, c) for k, c in unknown_counts.items() if k[0] != "com.apple.iphone.axserver"]
print("--- lshost unknown summary (%d distinct, com.apple.iphone.axserver=%d across %d pids) ---" % (len(other_unknown), axserver_total, len(axserver_by_pid)))
if axserver_by_pid:
    top_ax = sorted(axserver_by_pid.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    print("--- com.apple.iphone.axserver unknown by pid (top %d of %d) ---" % (len(top_ax), len(axserver_by_pid)))
    for pid, count in top_ax:
        print("%5dx pid %s: %s" % (count, pid, axserver_sample[pid]))
for key, count in sorted(other_unknown, key=lambda kv: (-kv[1], kv[0])):
    print("%5dx %s" % (count, unknown_sample[key]))

if vot_pids:
    vot_lines = []
    for vpid in vot_pids:
        vot_lines.extend(unknown_by_pid.get(vpid, ()))
    print("--- vot (pids %s) lshost unknown lines (%d) ---" % (",".join(vot_pids), len(vot_lines)))
    for line in vot_lines:
        print(line)

print("--- vot/TTS/axassetsd/mobileassetd/pkd/scrod/UIProbe lines (%d, showing %d) ---" % (daemon_diag_total, len(daemon_diag_lines)))
for line in daemon_diag_lines:
    print(line)

if first_uiprobe_pid:
    pid_re = re.compile(r'\b' + re.escape(first_uiprobe_pid) + r'\b')
    uiprobe_pid_lines = []
    ax_dup_count = 0
    with open(path, "r", errors="replace") as fh:
        for raw in fh:
            line = raw.rstrip("\r\n")
            if "IOSurface not available" in line or not pid_re.search(line):
                continue
            if 'lshost: unknown "com.apple.iphone.axserver"' in line:
                ax_dup_count += 1
                if ax_dup_count > 2:
                    continue
            uiprobe_pid_lines.append(line)
            if len(uiprobe_pid_lines) >= 40:
                break
    print("--- first UIProbe pid %s lines (showing %d, suppressed %d extra axserver unknown) ---" % (
        first_uiprobe_pid, len(uiprobe_pid_lines), max(0, ax_dup_count - 2),
    ))
    for line in uiprobe_pid_lines:
        print(line)
else:
    print("--- first UIProbe pid not found in launch log ---")

print("--- oslog tap summary (total=%d, err/fault=%d, uaf_lock_suppressed=%d, voice_matches=%d) ---" % (
    oslog_total, len(oslog_err_fault), max(0, oslog_err_uaf_suppressed - 2), len(oslog_voicedb),
))
if oslog_before_first_crash:
    print("--- last %d oslog lines before first crash ---" % len(oslog_before_first_crash))
    for line in oslog_before_first_crash:
        print(line)
elif oslog_recent:
    print("--- last %d oslog lines ---" % len(oslog_recent))
    for line in oslog_recent:
        print(line)
if oslog_voicedb:
    print("--- oslog voice/TTS/OnDisk/entitlement lines (%d) ---" % len(oslog_voicedb))
    for line in oslog_voicedb:
        print(line)
if oslog_err_fault:
    print("--- oslog error/fault lines (%d, UAF lock noise suppressed) ---" % len(oslog_err_fault))
    for line in oslog_err_fault:
        print(line)

print("--- Accessibility / Speech / VoiceServices files under device data ---")
for sub in ("Library/Accessibility", "Library/Speech", "Library/VoiceServices", "Library/AssetsV2"):
    sub_dir = os.path.join(dev_data, sub)
    if os.path.isdir(sub_dir):
        entries = []
        for dp, _dn, fn in os.walk(sub_dir):
            for f in sorted(fn):
                fp = os.path.join(dp, f)
                try:
                    sz = os.path.getsize(fp)
                except OSError:
                    sz = -1
                entries.append("%s (%d bytes)" % (os.path.relpath(fp, dev_data), sz))
                if len(entries) >= 40:
                    break
            if len(entries) >= 40:
                break
        print("%s: %d file(s): %s" % (sub, len(entries), ", ".join(entries)))
    else:
        print("%s: absent" % sub)

voicedb_path = os.path.join(dev_data, "Library", "Accessibility", "voicedb.sqlite")
if os.path.isfile(voicedb_path):
    print("--- voicedb.sqlite summary ---")
    try:
        import sqlite3
        con = sqlite3.connect("file:%s?mode=ro" % voicedb_path, uri=True)
        cur = con.cursor()
        tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        for tbl in tables:
            cols = [r[1] for r in cur.execute('PRAGMA table_info("%s")' % tbl.replace('"', '""'))]
            cnt = cur.execute('SELECT COUNT(*) FROM "%s"' % tbl.replace('"', '""')).fetchone()[0]
            print("table %s: %d row(s), cols=%s" % (tbl, cnt, ",".join(cols[:20])))
            if tbl == "voices" and "loaderId" in cols:
                by_loader = cur.execute(
                    'SELECT loaderId, state, COUNT(*), SUM(CASE WHEN diskSizeBytes > 0 THEN 1 ELSE 0 END) '
                    'FROM voices GROUP BY loaderId, state ORDER BY COUNT(*) DESC'
                ).fetchall()
                print("  by (loaderId, state, total, disk>0): %r" % (by_loader,))
                en_rows = cur.execute(
                    "SELECT voiceId, loaderId, name, quality, type, state, downloadSizeBytes, diskSizeBytes, primaryLocales "
                    "FROM voices WHERE primaryLocales LIKE '%en%' LIMIT 15"
                ).fetchall()
                print("  en* rows (%d shown):" % len(en_rows))
                for row in en_rows:
                    print("    %s" % (repr(row)[:220],))
            elif cnt > 0 and cnt <= 500:
                sample = cur.execute('SELECT * FROM "%s" LIMIT 5' % tbl.replace('"', '""')).fetchall()
                for row in sample:
                    print("  row: %s" % (repr(row)[:220],))
        con.close()
    except Exception as exc:
        print("voicedb.sqlite inspect error: %s" % exc)

print("--- RuntimeRoot TTS / Speech / VoiceServices directories ---")
for rel_dir in (
    "System/Library/PrivateFrameworks/VoiceServices.framework/TTSResources",
    "System/Library/PrivateFrameworks/VoiceServices.framework/TTSResources/en-US",
    "System/Library/Speech",
    "System/Library/PrivateFrameworks/TextToSpeech.framework",
    "System/Library/PrivateFrameworks/TextToSpeechBundleSupport.framework",
    "System/Library/PrivateFrameworks/SiriTTSService.framework",
    "System/Library/AssetsV2",
):
    full_dir = os.path.join(simroot, rel_dir)
    if os.path.isdir(full_dir):
        items = []
        for dp, dn, fn in os.walk(full_dir):
            dn.sort()
            for name in sorted(fn):
                items.append(os.path.relpath(os.path.join(dp, name), full_dir))
                if len(items) >= 25:
                    break
            if len(items) >= 25:
                break
        print("%s: >=%d file(s): %s" % (rel_dir, len(items), ", ".join(items[:20])))
    else:
        print("%s: absent" % rel_dir)

print("--- Accessibility & VoiceOver preference plists ---")
for plist_name in ("com.apple.Accessibility.plist", "com.apple.VoiceOverTouch.plist"):
    plist_path = os.path.join(dev_data, "Library", "Preferences", plist_name)
    if os.path.isfile(plist_path):
        try:
            with open(plist_path, "rb") as pfh:
                doc = plistlib.load(pfh)
            print("%s: exists (%d bytes) -> %r" % (plist_path, os.path.getsize(plist_path), doc))
        except Exception as exc:
            print("%s: exists (%d bytes), parse error: %s" % (plist_path, os.path.getsize(plist_path), exc))
    else:
        print("%s: MISSING" % plist_path)

print("--- simbridge lines (%d) ---" % len(simbridge_lines))
for line in simbridge_lines:
    print(line)
PY
  fi
  echo "vo789: FAIL live VoiceOver XCUITest failed (rc $rc)" >&2
  [ ! -s "$work/verdict.txt" ] || cat "$work/verdict.txt" >&2
  exit "$rc"
fi

echo "vo789: ok live VoiceOver XCUITest passed in $(( $(date +%s) - LANE_T0 )) s"
