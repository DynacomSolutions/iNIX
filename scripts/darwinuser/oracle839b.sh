#!/bin/bash
# 10.INIX-839: Mac oracle, second part: is ENABLE_XOJIT_PREVIEWS (the swift-build previewStyle gate of the debug-dylib split) observable on the Mac?
# Records, on the 754 fixture examples/xcodegen-protobuf (same setup as oracle839.sh):
#   - every XOJIT / PREVIEW key of `-showBuildSettings -json`;
#   - `build -verbose`: every log line naming XOJIT, previewStyle, PreviewsJIT, debug_dylib or __preview;
#   - the build description (XCBuildData: build-request.json, manifest.json, the .xcbuilddata attachments): every match of the same names;
#   - two control builds: ENABLE_XOJIT_PREVIEWS=NO and ENABLE_XOJIT_PREVIEWS=YES on the command line, and whether each has PingApp.debug.dylib and __preview.dylib.
# Only Apple's command-line tools and XcodeGen 2.46.0 (owner row 10.INIX-829) run. Workflow xctest-oracle.yml (runner xcode27).
set +e
cd "$(dirname "$0")/../.." || exit 1
W=$(mktemp -d)
step() { local n=$1; shift; perl -e 'alarm shift; exec @ARGV' 1200 "$@" >"$W/o" 2>"$W/e"; local rc=$?
  echo "--- $n exit $rc (stdout $(wc -l <"$W/o") lines)"; tail -15 "$W/e" | sed "s/^/$n stderr: /"; }
echo "=== INIX-839B HOST"; sw_vers; xcodebuild -version | head -2
F=$W/fx; cp -R examples/xcodegen-protobuf "$F"
curl -fsSL -o "$W/xcodegen.zip" https://github.com/yonaskolb/XcodeGen/releases/download/2.46.0/xcodegen.zip
(cd "$W" && unzip -q xcodegen.zip); XG=$(find "$W/xcodegen" -type f -name xcodegen | head -1)
"$XG" generate --spec "$F/generated/xcodegen.yml" --project "$F/generated" >/dev/null
R="$F/generated/PingApp.xcodeproj/project.xcworkspace/xcshareddata/swiftpm"; mkdir -p "$R"; cp "$F/Package.resolved" "$R/Package.resolved"
curl -fsSL -o "$W/protoc.zip" https://github.com/protocolbuffers/protobuf/releases/download/v36.2/protoc-36.2-osx-aarch_64.zip && (mkdir -p "$W/protoc" && cd "$W/protoc" && unzip -q ../protoc.zip)
export PROTOC_PATH="$W/protoc/bin/protoc"
# An array, not a function: step() runs its command through perl's exec, which cannot run a shell function.
X=(xcodebuild -project "$F/generated/PingApp.xcodeproj" -scheme PingApp -destination 'generic/platform=iOS Simulator'
   -skipPackagePluginValidation -skipMacroValidation -onlyUsePackageVersionsFromResolvedFile CODE_SIGNING_ALLOWED=NO)
PAT='XOJIT|previewStyle|PreviewStyle|PreviewsJIT|debug_dylib|DEBUG_DYLIB|__preview|ENABLE_PREVIEWS'

echo "=== INIX-839B SETTINGS JSON"
step json "${X[@]}" -derivedDataPath "$W/dd" -showBuildSettings -json
python3 - "$W/o" <<'PY'
import json, re, sys
for t in json.load(open(sys.argv[1])):
    for k, v in sorted(t.get("buildSettings", {}).items()):
        if re.search(r"XOJIT|PREVIEW|DEBUG_DYLIB", k): print("JSON", t.get("target"), k, "=", v)
PY

echo "=== INIX-839B VERBOSE BUILD"
step build "${X[@]}" -derivedDataPath "$W/dd" -verbose build
grep -nE "$PAT" "$W/o" | cut -c1-400 | head -80
echo "--- verbose build: matching lines $(grep -cE "$PAT" "$W/o"), XOJIT lines $(grep -c XOJIT "$W/o")"

echo "=== INIX-839B BUILD DESCRIPTION"
for f in $(find "$W/dd" -path '*XCBuildData*' -type f \( -name '*.json' -o -name '*.xcbuilddata' -o -name '*.yaml' -o -name '*.plist' \) | head -200); do
  n=$(grep -acE "XOJIT|previewStyle|PreviewStyle" "$f"); [ "$n" -gt 0 ] && { echo "FILE $f matches $n"; grep -aoE ".{0,160}(XOJIT|previewStyle|PreviewStyle).{0,160}" "$f" | head -20; }
done
find "$W/dd" -path '*XCBuildData*' -name 'build-request.json' | head -3 | while read f; do echo "BUILDREQUEST $f"; python3 -m json.tool "$f" | head -120; done
grep -rlaE "XOJIT" "$W/dd" 2>/dev/null | head -20 | sed 's/^/ANYFILE /'

for v in NO YES; do
  echo "=== INIX-839B CONTROL ENABLE_XOJIT_PREVIEWS=$v"
  step "ctl$v" "${X[@]}" -derivedDataPath "$W/dd$v" ENABLE_XOJIT_PREVIEWS=$v build
  A=$(find "$W/dd$v" -type d -name PingApp.app -path '*Products*' | head -1)
  for b in PingApp PingApp.debug.dylib __preview.dylib; do [ -e "$A/$b" ] && echo "CTL $v has $b $(stat -f %z "$A/$b")" || echo "CTL $v lacks $b"; done
  grep -cE "ConstructStubExecutorLinkFileList|ExecutorLinkFileList" "$W/o" | sed "s/^/CTL $v stub-task lines /"
done
echo "=== INIX-839B END"
