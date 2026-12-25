#!/bin/bash
# 2.INIX-500: (A) Xcode 27 builds a Swift Testing bundle (SwiftPM package with the same source as examples/xctest-probe/Tests/SwiftTestingTests.swift) for the iOS 27.0 simulator and runs it;
# (B) dumps it next to our Linux-built SwiftTests.xctest (Info.plist, linked libraries, load commands, sections, undefined symbols); (C) runs our bundle hosted by the UIScene host and hostless.
# Workflow xctest-oracle.yml job xctest-oracle27. Results print between markers; always exits 0.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
W="${RUNNER_TEMP:-/tmp}/inix500"; rm -rf "$W"; mkdir -p "$W/a"; tar -C "$W/a" -xzf examples/xctest-oracle/bundles-avail.tar.gz
H="$W/a/iossimulator/UIProbe.app"; DEV="$(xcode-select -p)"
echo "=== INIX-500 HOST"; xcodebuild -version
U=$(to 120 scripts/xctest/sim_create.sh inix-500); echo "udid $U"
to 180 xcrun simctl boot "$U"; to 300 xcrun simctl bootstatus "$U" -b >/dev/null 2>&1; echo "bootstatus exit $?"
dump() { # dump LABEL BUNDLE_DIR BINARY
  echo "##### DUMP $1"; ls -R "$2" | head -30
  echo "--- Info.plist"; plutil -p "$2/Info.plist" 2>&1 | head -40
  echo "--- otool -L"; otool -L "$3" | sed 1d
  echo "--- load commands"; otool -l "$3" | grep -E "^ *cmd |LC_RPATH|path " | grep -v "^ *cmdsize" | awk '/cmd/{c=$2} /path/{print c, $2}' | sort | uniq -c | head -30
  echo "--- sections"; otool -l "$3" | grep -E "sectname|segname" | paste - - | awk '{print $2, $4}' | head -60
  echo "--- undefined symbols (Testing/XCTest related)"; nm -u "$3" 2>/dev/null | grep -i -E "Testing|XCTest|swift_" | head -30
  echo "--- exported symbols"; nm -gU "$3" 2>/dev/null | head -20
}
echo "=== INIX-500 XCODEBUILT"
P="$W/pkg"; mkdir -p "$P/Sources/Lib" "$P/Tests/SwiftTests"
cat > "$P/Package.swift" <<'EOF'
// swift-tools-version: 6.0
import PackageDescription
let package = Package(name: "SwiftTests", platforms: [.iOS(.v17), .macOS(.v14)], products: [.library(name: "Lib", targets: ["Lib"])],
  targets: [.target(name: "Lib"), .testTarget(name: "SwiftTests", dependencies: ["Lib"])])
EOF
echo "public func lib() {}" > "$P/Sources/Lib/Lib.swift"; cp examples/xctest-probe/Tests/SwiftTestingTests.swift "$P/Tests/SwiftTests/"
(cd "$P" && to 120 xcodebuild -list 2>&1 | tail -12)
SCHEME=$(cd "$P" && xcodebuild -list 2>/dev/null | sed -n '/Schemes:/,$p' | sed 1d | sed 's/^ *//' | grep -v '^$' | head -5 | tr '\n' ' ' | awk '{for(i=1;i<=NF;i++) if($i ~ /Tests|Package/){print $i; exit} print $1}'); echo "scheme $SCHEME"
(cd "$P" && to 900 xcodebuild build-for-testing -scheme "$SCHEME" -destination "id=$U" -derivedDataPath "$W/dd" >"$W/build.log" 2>&1; echo "build exit $?"; grep -E "error:|BUILD|TEST BUILD" "$W/build.log" | head -10)
find "$W/dd/Build/Products" -maxdepth 3 | head -30
XB=$(find "$W/dd/Build/Products" -name "*.xctest" -maxdepth 3 | head -1); echo "xcode bundle $XB"
XBIN="$XB/$(basename "$XB" .xctest)"; [ -f "$XBIN" ] || XBIN=$(find "$XB" -type f -perm +111 | head -1)
dump xcode-built "$XB" "$XBIN"
echo "--- xctestrun"; for f in "$W"/dd/Build/Products/*.xctestrun; do plutil -convert xml1 -o - "$f" | head -80; done
echo "--- run Xcode-built bundle"
(cd "$P" && to 600 xcodebuild test-without-building -scheme "$SCHEME" -destination "id=$U" -derivedDataPath "$W/dd" >"$W/xr.log" 2>&1; echo "xcodebuild exit $?")
grep -E "Test run|Test Case|Executed|Test .*passed|Test .*failed|✔|✘|◇|TEST EXECUTE|error" "$W/xr.log" | cut -c1-300 | head -40
echo "=== INIX-500 OURS"
OB="$H/PlugIns/SwiftTests.xctest"; dump ours "$OB" "$OB/SwiftTests"
echo "=== INIX-500 OURS HOSTED"
for f in "$H"/PlugIns/*.xctest "$H"; do codesign --force --sign - --timestamp=none "$f" 2>&1 | tail -1; done
python3 - "$W" <<'PY'
import plistlib, sys
W = sys.argv[1]; root = "__TESTROOT__"
def entry(n):
    return {"BlueprintName": n, "ProductModuleName": n, "IsAppHostedTestBundle": True, "TestHostPath": f"{root}/UIProbe.app", "TestBundlePath": f"__TESTHOST__/PlugIns/{n}.xctest",
            "TestHostBundleIdentifier": "uk.co.dynacom.inix.uiprobe", "DependentProductPaths": [f"{root}/UIProbe.app", f"{root}/UIProbe.app/PlugIns/{n}.xctest"], "CommandLineArguments": [],
            "EnvironmentVariables": {"OS_ACTIVITY_DT_MODE": "YES", "TERM": "dumb"},
            "TestingEnvironmentVariables": {"DYLD_FRAMEWORK_PATH": root + ":__PLATFORMS__/iPhoneSimulator.platform/Developer/Library/Frameworks:__PLATFORMS__/iPhoneSimulator.platform/Developer/Library/PrivateFrameworks",
                                            "DYLD_LIBRARY_PATH": root + ":__PLATFORMS__/iPhoneSimulator.platform/Developer/usr/lib",
                                            "DYLD_INSERT_LIBRARIES": "__SIMRUNTIMEROOT__/usr/lib/libMainThreadChecker.dylib:/usr/lib/libRPAC.dylib"}}
plistlib.dump({"SwiftTests": entry("SwiftTests"), "UnitTests": entry("UnitTests"), "__xctestrun_metadata__": {"FormatVersion": 1}}, open(f"{W}/hosted.xctestrun", "wb"))
PY
rm -rf "$W/h"; mkdir "$W/h"; cp -R "$H" "$W/h/UIProbe.app"; cp "$W/hosted.xctestrun" "$W/h/"
to 150 xcodebuild test-without-building -xctestrun "$W/h/hosted.xctestrun" -destination "id=$U" >"$W/hosted.log" 2>&1; echo "xcodebuild exit $?"
grep -v -E "^\s*$|Malformed bundle|DVTAssert|^Details|^Object|^Method|^Thread|feedbackassistant" "$W/hosted.log" | cut -c1-300 | tail -40
to 120 xcrun simctl shutdown "$U"; to 120 xcrun simctl delete "$U"
echo "=== INIX-500 END"
