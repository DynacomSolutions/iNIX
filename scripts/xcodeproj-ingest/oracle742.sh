#!/bin/bash
# 10.INIX-742, 10.INIX-743: Mac oracle for the consumer `.xcodeproj` test and archive actions (inix-xcodebuild, docs/consumer-ci.md).
#   gh workflow run xctest-oracle.yml -R DynacomSolutions/iNIX --ref BRANCH -f ref=BRANCH -f script=scripts/xcodeproj-ingest/oracle742.sh -f runner=xcode27
# Projects: the sample examples/consumer-ci/ConsumerHostApp.xcodeproj, and every ORACLE742_EXTRA tarball (a project tree, NAME.tgz with NAME/PROJECT.xcodeproj
# and its scheme of the same name; default: oracle742/*.tgz in the checkout, which only a throwaway oracle branch carries). For each, as a consumer's
# Mac job ran them (auralos ci.yml before 3.18):
#   xcodebuild -project P -scheme S -configuration Debug -destination 'platform=iOS Simulator,id=<an available iPhone>' CODE_SIGNING_ALLOWED=NO test
#   xcodebuild -project P -scheme S -configuration Release -destination generic/platform=iOS -archivePath A CODE_SIGNING_ALLOWED=NO archive
# and prints, between `=== INIX-742 ...` markers: the test log's test lines and exit code, the Debug-iphonesimulator products (find), the sample's run with
# TEST_RUNNER_CONSUMER_CI_FAIL=1, and the archive's file list, its Info.plist, the app's Info.plist, architectures, LC_BUILD_VERSION, linked libraries,
# signature state, UUIDs and the asset catalogue's renditions. compare742.py reads this log.
set -u
R=$(cd "$(dirname "$0")/../.." && pwd); W=${RUNNER_TEMP:-${TMPDIR:-/tmp}}/oracle742; rm -rf "$W"; mkdir -p "$W"
m() { echo; echo "=== INIX-742 $*"; }
m ENV; sw_vers; xcodebuild -version; xcrun simctl list runtimes | grep -i ios
UDID=$(xcrun simctl list devices available -j | python3 -c '
import json, sys
d = json.load(sys.stdin)["devices"]
ios = sorted((k for k in d if ".iOS-" in k), key=lambda k: [int(x) for x in k.rsplit(".iOS-", 1)[1].split("-")])
for k in reversed(ios):
    for x in d[k]:
        if x["name"].startswith("iPhone"): print(x["udid"]); sys.exit(0)
sys.exit(1)') || { echo "no available iPhone simulator"; exit 1; }
xcrun simctl list devices | grep "$UDID"
# the sample, then each extra tree: NAME PROJECT_DIR
projs=("ConsumerHostApp $R/examples/consumer-ci")
for t in ${ORACLE742_EXTRA:-$R/oracle742/*.tgz}; do
  [ -f "$t" ] || continue; n=$(basename "$t" .tgz); mkdir -p "$W/src"; tar -xzf "$t" -C "$W/src"
  p=$(ls -d "$W/src/$n"/*.xcodeproj | head -n 1); projs+=("$(basename "$p" .xcodeproj) $(dirname "$p")")
done
for e in "${projs[@]}"; do
  set -- $e; S=$1 P=$2; DD=$W/dd-$S
  m "$S TEST"
  xcodebuild -project "$P/$S.xcodeproj" -scheme "$S" -configuration Debug -destination "platform=iOS Simulator,id=$UDID" -derivedDataPath "$DD" \
    CODE_SIGNING_ALLOWED=NO test > "$W/$S-test.log" 2>&1; rc=$?
  grep -E '^(Test Suite |Test Case |\t Executed |\*\* TEST|.*error:)' "$W/$S-test.log"; echo "exit $rc"
  [ $rc -eq 0 ] || tail -n 60 "$W/$S-test.log"
  m "$S TEST PRODUCTS"
  (cd "$DD/Build/Products/Debug-iphonesimulator" && find . -not -path '*/_CodeSignature/*' | sort)
  m "$S TEST HOST INFO"
  plutil -convert xml1 -o - "$DD/Build/Products/Debug-iphonesimulator/$S.app/Info.plist"
  for f in "$DD/Build/Products/Debug-iphonesimulator/$S.app/$S" "$DD/Build/Products/Debug-iphonesimulator/$S.app/PlugIns/${S}Tests.xctest/${S}Tests"; do
    echo "--- $(basename "$f")"; otool -L "$f" | tail -n +2; otool -l "$f" | grep -A4 LC_BUILD_VERSION | grep -E 'platform|minos|sdk'
  done
  if [ "$S" = ConsumerHostApp ]; then
    m "$S TEST FAIL"
    TEST_RUNNER_CONSUMER_CI_FAIL=1 xcodebuild -project "$P/$S.xcodeproj" -scheme "$S" -configuration Debug -destination "platform=iOS Simulator,id=$UDID" \
      -derivedDataPath "$DD" CODE_SIGNING_ALLOWED=NO test > "$W/$S-fail.log" 2>&1; rc=$?
    grep -E '^(Test Suite |Test Case |\t Executed |\*\* TEST|.*error:)' "$W/$S-fail.log"; echo "exit $rc"
  fi
  m "$S ARCHIVE"
  A=$W/$S.xcarchive
  xcodebuild -project "$P/$S.xcodeproj" -scheme "$S" -configuration Release -destination generic/platform=iOS -archivePath "$A" -derivedDataPath "$W/dda-$S" \
    CODE_SIGNING_ALLOWED=NO archive > "$W/$S-archive.log" 2>&1; rc=$?
  grep -E '^\*\* ARCHIVE|error:' "$W/$S-archive.log"; echo "exit $rc"
  [ $rc -eq 0 ] || { tail -n 60 "$W/$S-archive.log"; continue; }
  m "$S ARCHIVE FILES"
  (cd "$A" && find . | sort)
  m "$S ARCHIVE INFO"
  plutil -convert xml1 -o - "$A/Info.plist"
  m "$S ARCHIVE APP INFO"
  plutil -convert xml1 -o - "$A/Products/Applications/$S.app/Info.plist"
  m "$S ARCHIVE BINARY"
  b=$A/Products/Applications/$S.app/$S
  lipo -archs "$b"; otool -l "$b" | grep -A4 LC_BUILD_VERSION | grep -E 'platform|minos|sdk'; otool -L "$b" | tail -n +2
  echo "--- signature"; codesign -dvvv "$b" 2>&1 | head -n 20
  echo "--- uuid"; dwarfdump --uuid "$b"; dwarfdump --uuid "$A/dSYMs/$S.app.dSYM" 2>&1
  echo "--- symbols"; nm -ap "$b"
  echo "--- load commands"; otool -l "$b"
  echo "--- before strip"; u=$W/dda-$S/Build/Intermediates.noindex/ArchiveIntermediates/$S/BuildProductsPath/Release-iphoneos/$S.app/$S; nm -ap "$u" | wc -l; nm -ap "$u" | grep -vc ' - ' || true
  echo "--- sizes"; (cd "$A/Products/Applications/$S.app" && find . -type f -not -path './_CodeSignature/*' -exec stat -f '%z %N' {} + | sort -k2)
  m "$S ARCHIVE ASSETS"
  xcrun --sdk iphoneos assetutil --info "$A/Products/Applications/$S.app/Assets.car"
  m "$S ARCHIVE BUILD SETTINGS"
  grep -E '^(Ld|CodeSign|GenerateDSYMFile|Strip|CompileAssetCatalog|ProcessInfoPlistFile|CopySwiftLibs|ValidateEmbeddedBinary|Validate|SetMode|SetOwnerAndGroup|Touch|RegisterExecutionPolicyException|ProcessProductPackaging|CopyPlistFile|ProcessProductPackagingDER) ' "$W/$S-archive.log" | sed "s|$W|W|g" | sort | uniq
done
m END
