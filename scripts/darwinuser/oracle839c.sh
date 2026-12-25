#!/bin/bash
# 10.INIX-839: Mac oracle, third part: for which xcodebuild commands does Xcode put the synthesized ENABLE_PREVIEWS=NO / ENABLE_XOJIT_PREVIEWS=YES
# overrides into its build request (oracle839b.sh saw them for `build`, schemeCommand launch)? On the 754 fixture examples/xcodegen-protobuf, for
# build, build-for-testing, test (an available iPhone simulator; the fixture has no test target) and archive (generic iOS device), records:
#   - exit code and the last stderr lines;
#   - every XCBuildData/*.xcbuilddata/build-request.json: buildCommand, schemeCommand, the commandLine and synthesized override tables;
#   - whether the built PingApp.app has PingApp.debug.dylib and __preview.dylib.
# Only Apple's command-line tools and XcodeGen 2.46.0 (owner row 10.INIX-829) run. Workflow xctest-oracle.yml (runner xcode27).
set +e
cd "$(dirname "$0")/../.." || exit 1
W=$(mktemp -d)
echo "=== INIX-839C HOST"; sw_vers; xcodebuild -version | head -2
F=$W/fx; cp -R examples/xcodegen-protobuf "$F"
curl -fsSL -o "$W/xcodegen.zip" https://github.com/yonaskolb/XcodeGen/releases/download/2.46.0/xcodegen.zip
(cd "$W" && unzip -q xcodegen.zip); XG=$(find "$W/xcodegen" -type f -name xcodegen | head -1)
"$XG" generate --spec "$F/generated/xcodegen.yml" --project "$F/generated" >/dev/null
R="$F/generated/PingApp.xcodeproj/project.xcworkspace/xcshareddata/swiftpm"; mkdir -p "$R"; cp "$F/Package.resolved" "$R/Package.resolved"
curl -fsSL -o "$W/protoc.zip" https://github.com/protocolbuffers/protobuf/releases/download/v36.2/protoc-36.2-osx-aarch_64.zip && (mkdir -p "$W/protoc" && cd "$W/protoc" && unzip -q ../protoc.zip)
export PROTOC_PATH="$W/protoc/bin/protoc"
SIM=$(xcrun simctl list devices available -j | python3 -c 'import json,sys; d=json.load(sys.stdin)["devices"]; print(next((x["udid"] for k,v in d.items() if "iOS" in k for x in v if x["name"].startswith("iPhone")), ""))')
echo "simulator for test: ${SIM:-none}"
X=(xcodebuild -project "$F/generated/PingApp.xcodeproj" -scheme PingApp -skipPackagePluginValidation -skipMacroValidation -onlyUsePackageVersionsFromResolvedFile CODE_SIGNING_ALLOWED=NO)
one() {  # NAME DESTINATION ACTION...
  local n=$1 dest=$2; shift 2
  echo "=== INIX-839C COMMAND $n"
  perl -e 'alarm shift; exec @ARGV' 1500 "${X[@]}" -destination "$dest" -derivedDataPath "$W/dd-$n" "$@" >"$W/$n.out" 2>"$W/$n.err"; echo "--- $n exit $?"
  tail -8 "$W/$n.err" | sed "s/^/$n stderr: /"; grep -E '^\*\* .* \*\*$' "$W/$n.out" | sed "s/^/$n result: /"
  find "$W/dd-$n" -path '*XCBuildData*' -name build-request.json | sort | while read f; do echo "--- $n request $(basename "$(dirname "$f")")"
    python3 - "$f" <<'PY'
import json, sys
r = json.load(open(sys.argv[1])); p = r.get("parameters", {}); o = p.get("overrides", {})
print("buildCommand", json.dumps(r.get("buildCommand"), sort_keys=True)); print("schemeCommand", r.get("schemeCommand"), "action", p.get("action"), "configuration", p.get("configurationName"))
for t in ("commandLine", "synthesized", "environment", "toolchainOverride"):
    if t in o: print("overrides", t, json.dumps(o[t].get("table", o[t]), sort_keys=True))
PY
  done
  for a in $(find "$W/dd-$n" "$W/archive.xcarchive" -type d -name PingApp.app 2>/dev/null | sort); do
    echo "--- $n app ${a#$W/}"; for b in PingApp PingApp.debug.dylib __preview.dylib; do [ -e "$a/$b" ] && echo "$n has $b $(stat -f %z "$a/$b")" || echo "$n lacks $b"; done
  done
}
one build 'generic/platform=iOS Simulator' build
one build-for-testing 'generic/platform=iOS Simulator' build-for-testing
if [ -n "$SIM" ]; then one test "platform=iOS Simulator,id=$SIM" test; else echo "=== INIX-839C COMMAND test skipped: no iPhone simulator"; fi
one archive 'generic/platform=iOS' archive -archivePath "$W/archive.xcarchive"
echo "=== INIX-839C END"
