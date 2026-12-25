#!/bin/bash
# 10.INIX-839: Mac oracle, fourth part: the build request of `xcodebuild test` (oracle839c.sh could not run it: the 754 fixture has no test
# target). A copy of examples/xcodegen-protobuf gets one minimal XCTest target, PingAppTests (bundle.unit-test, host app PingApp, one test that
# passes), in the PingApp scheme's test action. Records, for `test` on an available iPhone simulator and, as the control, `build-for-testing`:
#   - exit code and the result line;
#   - every XCBuildData/*.xcbuilddata/build-request.json: buildCommand, schemeCommand, the commandLine and synthesized override tables;
#   - whether PingApp.app has PingApp.debug.dylib and __preview.dylib.
# Only Apple's command-line tools and XcodeGen 2.46.0 (owner row 10.INIX-829) run. Workflow xctest-oracle.yml (runner xcode27).
set +e
cd "$(dirname "$0")/../.." || exit 1
W=$(mktemp -d)
echo "=== INIX-839D HOST"; sw_vers; xcodebuild -version | head -2
F=$W/fx; cp -R examples/xcodegen-protobuf "$F"
mkdir -p "$F/Tests"
cat > "$F/Tests/PingAppTests.swift" <<'SWIFT'
import XCTest

final class PingAppTests: XCTestCase {
    func testPasses() { XCTAssertEqual(1 + 1, 2) }
}
SWIFT
python3 - "$F/generated/xcodegen.yml" <<'PY'
import sys
p = sys.argv[1]; s = open(p).read()
assert '    scheme: {}\n' in s
s = s.replace('    scheme: {}\n', '    scheme:\n      testTargets:\n        - PingAppTests\n', 1)
s += '''  "PingAppTests":
    type: bundle.unit-test
    platform: iOS
    sources:
      - path: ../Tests
    dependencies:
      - target: PingApp
    settings:
      base:
        PRODUCT_BUNDLE_IDENTIFIER: "dev.inix.pingapp.tests"
        GENERATE_INFOPLIST_FILE: YES
'''
open(p, "w").write(s)
PY
echo "--- xcodegen.yml targets and scheme"; grep -nE '^  "|scheme|testTargets|PingAppTests' "$F/generated/xcodegen.yml"
curl -fsSL -o "$W/xcodegen.zip" https://github.com/yonaskolb/XcodeGen/releases/download/2.46.0/xcodegen.zip
(cd "$W" && unzip -q xcodegen.zip); XG=$(find "$W/xcodegen" -type f -name xcodegen | head -1)
"$XG" generate --spec "$F/generated/xcodegen.yml" --project "$F/generated" >/dev/null; echo "xcodegen exit $?"
R="$F/generated/PingApp.xcodeproj/project.xcworkspace/xcshareddata/swiftpm"; mkdir -p "$R"; cp "$F/Package.resolved" "$R/Package.resolved"
curl -fsSL -o "$W/protoc.zip" https://github.com/protocolbuffers/protobuf/releases/download/v36.2/protoc-36.2-osx-aarch_64.zip && (mkdir -p "$W/protoc" && cd "$W/protoc" && unzip -q ../protoc.zip)
export PROTOC_PATH="$W/protoc/bin/protoc"
SIM=$(xcrun simctl list devices available -j | python3 -c 'import json,sys; d=json.load(sys.stdin)["devices"]; print(next((x["udid"] for k,v in d.items() if "iOS" in k for x in v if x["name"].startswith("iPhone")), ""))')
echo "simulator for test: ${SIM:-none}"
X=(xcodebuild -project "$F/generated/PingApp.xcodeproj" -scheme PingApp -skipPackagePluginValidation -skipMacroValidation -onlyUsePackageVersionsFromResolvedFile CODE_SIGNING_ALLOWED=NO)
one() {  # NAME DESTINATION ACTION...
  local n=$1 dest=$2; shift 2
  echo "=== INIX-839D COMMAND $n"
  perl -e 'alarm shift; exec @ARGV' 1800 "${X[@]}" -destination "$dest" -derivedDataPath "$W/dd-$n" "$@" >"$W/$n.out" 2>"$W/$n.err"; echo "--- $n exit $?"
  tail -8 "$W/$n.err" | sed "s/^/$n stderr: /"; grep -E '^\*\* .* \*\*$|Executed [0-9]+ test|Test Suite .* (passed|failed)' "$W/$n.out" | sed "s/^/$n result: /" | head -8
  find "$W/dd-$n" -path '*XCBuildData*' -name build-request.json | sort | while read f; do echo "--- $n request $(basename "$(dirname "$f")")"
    python3 - "$f" <<'PY'
import json, sys
r = json.load(open(sys.argv[1])); p = r.get("parameters", {}); o = p.get("overrides", {})
print("buildCommand", json.dumps(r.get("buildCommand"), sort_keys=True)); print("schemeCommand", r.get("schemeCommand"), "action", p.get("action"), "configuration", p.get("configurationName"))
print("targets", len(r.get("configuredTargets", [])))
for t in ("commandLine", "synthesized", "environment", "toolchainOverride"):
    if t in o: print("overrides", t, json.dumps(o[t].get("table", o[t]), sort_keys=True))
PY
  done
  for a in $(find "$W/dd-$n" -type d -name PingApp.app -path '*Products*' 2>/dev/null | sort); do
    echo "--- $n app ${a#$W/}"; for b in PingApp PingApp.debug.dylib __preview.dylib; do [ -e "$a/$b" ] && echo "$n has $b $(stat -f %z "$a/$b")" || echo "$n lacks $b"; done
  done
}
one build-for-testing 'generic/platform=iOS Simulator' build-for-testing
if [ -n "$SIM" ]; then one test "platform=iOS Simulator,id=$SIM" test; else echo "=== INIX-839D COMMAND test skipped: no iPhone simulator"; fi
echo "=== INIX-839D END"
