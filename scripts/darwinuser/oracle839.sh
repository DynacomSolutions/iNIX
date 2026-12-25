#!/bin/bash
# 10.INIX-839: Mac oracle for Xcode's Debug debug-dylib split (stub + <App>.debug.dylib + __preview.dylib), on the 754 fixture
# examples/xcodegen-protobuf. Records:
#   - the build settings that decide the split (-showBuildSettings: ENABLE_PREVIEWS, ENABLE_XOJIT_PREVIEWS, ENABLE_DEBUG_DYLIB*, EXECUTABLE_DEBUG_DYLIB*,
#     SWIFT_OPTIMIZATION_LEVEL, and every other *PREVIEW* / *DEBUG_DYLIB* / *BLANK* / *STUB* key);
#   - the full Ld commands of the three files and the executor link-file list, for arm64;
#   - otool -l (load commands), -L, and the __TEXT,__debug_* section bytes of the three built files.
# Only Apple's command-line tools and XcodeGen 2.46.0 (owner row 10.INIX-829) run. Workflow xctest-oracle.yml (runner xcode27).
set +e
cd "$(dirname "$0")/../.." || exit 1
W=$(mktemp -d)
step() { local n=$1; shift; perl -e 'alarm shift; exec @ARGV' 1200 "$@" >"$W/o" 2>"$W/e"; local rc=$?
  echo "--- $n"; cat "$W/o"; echo "--- $n stderr"; tail -30 "$W/e"; echo "--- $n exit $rc"; }
echo "=== INIX-839 HOST"; sw_vers; xcodebuild -version | head -2
F=$W/fx; cp -R examples/xcodegen-protobuf "$F"
curl -fsSL -o "$W/xcodegen.zip" https://github.com/yonaskolb/XcodeGen/releases/download/2.46.0/xcodegen.zip
(cd "$W" && unzip -q xcodegen.zip); XG=$(find "$W/xcodegen" -type f -name xcodegen | head -1)
"$XG" generate --spec "$F/generated/xcodegen.yml" --project "$F/generated" >/dev/null
R="$F/generated/PingApp.xcodeproj/project.xcworkspace/xcshareddata/swiftpm"; mkdir -p "$R"; cp "$F/Package.resolved" "$R/Package.resolved"
curl -fsSL -o "$W/protoc.zip" https://github.com/protocolbuffers/protobuf/releases/download/v36.2/protoc-36.2-osx-aarch_64.zip && (mkdir -p "$W/protoc" && cd "$W/protoc" && unzip -q ../protoc.zip)
export PROTOC_PATH="$W/protoc/bin/protoc"
X=(xcodebuild -project "$F/generated/PingApp.xcodeproj" -scheme PingApp -destination 'generic/platform=iOS Simulator' -derivedDataPath "$W/dd"
   -skipPackagePluginValidation -skipMacroValidation -onlyUsePackageVersionsFromResolvedFile CODE_SIGNING_ALLOWED=NO)

echo "=== INIX-839 SETTINGS"
step showsettings "${X[@]}" -showBuildSettings
grep -E '^ *[A-Z0-9_]*(PREVIEW|DEBUG_DYLIB|XOJIT|BLANK|STUB|SWIFT_OPTIMIZATION_LEVEL|SWIFT_VERSION|GCC_OPTIMIZATION_LEVEL|ENABLE_DEBUG|ONLY_ACTIVE_ARCH|LD_ENTRY|EXECUTABLE_)[A-Z0-9_]* = ' "$W/o" | sed 's/^ */SETTING /'

echo "=== INIX-839 BUILD"
step build "${X[@]}" build
cp "$W/o" "$W/build.txt"
echo "--- Ld commands (arm64)"
awk '/^Ld .*\/arm64\/Binary\/(PingApp|PingApp\.debug\.dylib|__preview\.dylib) /{p=1} p{print} p&&/^$/{p=0}' "$W/build.txt"
echo "--- executor link-file list"
grep -E 'construct-stub-executor-link-file-list|ExecutorLinkFileList' "$W/build.txt" | head -8
find "$W/dd" -name '*ExecutorLinkFileList*' -type f | while read f; do echo "LISTFILE $f"; cat "$f"; done

echo "=== INIX-839 FILES"
A=$(find "$W/dd" -type d -name PingApp.app -path '*Products*' | head -1); echo "app $A"
for b in PingApp PingApp.debug.dylib __preview.dylib; do
  echo "--- $b $(stat -f %z "$A/$b")"; lipo -info "$A/$b"
  echo "--- $b otool -l (arm64)"; otool -arch arm64 -l "$A/$b"
  echo "--- $b otool -L (arm64)"; otool -arch arm64 -L "$A/$b"
  for s in __debug_dylib __debug_instlnm __debug_entry; do echo "--- $b section __TEXT,$s"; otool -arch arm64 -s __TEXT $s "$A/$b"; done
  echo "--- $b exported/undefined symbols (arm64)"; nm -arch arm64 -m "$A/$b" | grep -E 'debug|blank|preview|_main$|entry' | head -40
done
echo "=== INIX-839 END"
